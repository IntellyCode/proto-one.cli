import time
from collections.abc import Callable

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import SpeakerCorrected, SpeakerCorrection, SpeakerLabel, TurnRecord
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.display import display
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster
from jarvis.people.voice_gallery import VoiceGallery


class SpeakerCorrector:
    """Moves turns, and the voice clips in them, to the stored person who really spoke them.

    `correct` takes the stored person who spoke voiced turns and records one `SpeakerCorrection`
    for each segment of each turn's utterance that carries an embedding and a label of someone
    else: the segment's span, embedding and score, the attributed person (None for a temporary
    guest) and the corrected one. Each segment's clip moves at once through `VoiceGallery.move`,
    and its correction is stored as applied; the roster labels the segment as the corrected
    person, so a later correction moves the clip from there. The stored turns move to the
    corrected person, and one `SpeakerCorrected` carries their ids and the person's display. The
    person the turns were heard as keeps their name, their other turns and their other clips;
    a person whose last clip moves stays without a voice. Without `said_by`, the turns came
    from a guest without a name: each segment's clip leaves the person it was labelled as
    through `VoiceGallery.remove`, and the turns and their labels go to one new temporary guest
    of the conversation. Turns that share an utterance share its segments, and each segment is
    corrected once, under the first turn that holds it. Time comes from `now`.
    """

    def __init__(
        self,
        store: SpeakerCorrectionStore,
        roster: Roster,
        enrolment: Enrolment,
        gallery: VoiceGallery,
        turns: TurnLog,
        bus: EventBus,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._roster = roster
        self._enrolment = enrolment
        self._gallery = gallery
        self._turns = turns
        self._bus = bus
        self._now = now

    async def correct(self, said_by: str | None, turns: list[TurnRecord]) -> int | None:
        """Moves `turns` and their clips to the stored person named `said_by`.

        With `said_by` None, the clips leave the people they were labelled as and the turns go
        to a new temporary guest.

        Returns:
            The number of segments corrected, or None when nobody stored has that name.
        """
        if said_by is None:
            return await self._unplace(turns)
        person = await self._enrolment.named(said_by)
        if person is None:
            return None
        now = self._now()
        corrections = [
            SpeakerCorrection(
                segment_id=label.segment_id,
                start_ts=label.start_ts,
                end_ts=label.end_ts,
                attributed_id=label.person_id,
                corrected_id=person.person_id,
                turn_id=turn.turn_id,
                ts=now,
                score=label.score,
                embedding=vector.tolist(),
                applied_ts=now,
            )
            for turn, label in self._segments(turns)
            if label.person_id != person.person_id
            and (vector := self._roster.vector(label.segment_id)) is not None
        ]
        await self._store.add(corrections)
        for correction in corrections:
            await self._gallery.move(
                np.asarray(correction.embedding, dtype=np.float32),
                correction.attributed_id,
                correction.corrected_id,
            )
        moved = {
            turn.turn_id: person.person_id for turn in turns if turn.person_id != person.person_id
        }
        if moved:
            await self._turns.correct_persons(moved)
        self._roster.relabel(
            {correction.segment_id for correction in corrections}, person, person.person_id
        )
        turn_ids = [turn.turn_id for turn in turns]
        self._bus.publish(
            SpeakerCorrected(
                ts=now,
                turn_ids=turn_ids,
                person_id=person.person_id,
                display=display(person),
            )
        )
        logger.info(
            "Moved {} speaker clips and turns {} to {}",
            len(corrections),
            turn_ids,
            person.person_id,
        )
        return len(corrections)

    def _segments(self, turns: list[TurnRecord]) -> list[tuple[TurnRecord, SpeakerLabel]]:
        """Returns each labelled segment of `turns` once, paired with the first turn holding it."""
        found: dict[str, tuple[TurnRecord, SpeakerLabel]] = {}
        for turn in turns:
            for label in self._roster.labels(turn.utterance_id) if turn.utterance_id else []:
                found.setdefault(label.segment_id, (turn, label))
        return list(found.values())

    async def _unplace(self, turns: list[TurnRecord]) -> int:
        """Takes the clips of `turns` from their people and gives the turns a new guest."""
        guest = await self._enrolment.unplaced()
        labels = [label for _, label in self._segments(turns) if label.person_id is not None]
        removed = 0
        for label in labels:
            vector = self._roster.vector(label.segment_id)
            if vector is not None:
                await self._gallery.remove(vector, label.person_id)
                removed += 1
        await self._turns.correct_persons({turn.turn_id: guest.person_id for turn in turns})
        self._roster.relabel({label.segment_id for label in labels}, guest, None)
        turn_ids = [turn.turn_id for turn in turns]
        self._bus.publish(
            SpeakerCorrected(
                ts=self._now(),
                turn_ids=turn_ids,
                person_id=guest.person_id,
                display=display(guest),
            )
        )
        logger.info("Took {} speaker clips of turns {} to {}", removed, turn_ids, display(guest))
        return removed
