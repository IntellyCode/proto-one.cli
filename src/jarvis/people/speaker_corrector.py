import time
from collections.abc import Callable

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import SpeakerCorrected, SpeakerCorrection, TurnRecord
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.display import display
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster


class SpeakerCorrector:
    """Records people's corrections of who spoke turns.

    `correct` names the stored person who spoke voiced turns and records one
    `SpeakerCorrection` for each segment of each turn's utterance that carries an embedding and
    a label of someone else: the segment's span, embedding and score, the attributed person
    (None for a temporary guest) and the corrected one. Time comes from `now`. The stored turns
    move to the corrected person at once, and one `SpeakerCorrected` carries their ids and the
    person's display. The log line names the turns and the new person.
    """

    def __init__(
        self,
        store: SpeakerCorrectionStore,
        roster: Roster,
        enrolment: Enrolment,
        turns: TurnLog,
        bus: EventBus,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._roster = roster
        self._enrolment = enrolment
        self._turns = turns
        self._bus = bus
        self._now = now

    async def correct(self, said_by: str, turns: list[TurnRecord]) -> int | None:
        """Records that the person named `said_by` spoke each of `turns`.

        Returns:
            The number of segments corrected, or None when nobody stored has that name.
        """
        person = await self._enrolment.named(said_by)
        if person is None:
            return None
        corrections = [
            SpeakerCorrection(
                segment_id=label.segment_id,
                start_ts=label.start_ts,
                end_ts=label.end_ts,
                attributed_id=label.person_id,
                corrected_id=person.person_id,
                turn_id=turn.turn_id,
                ts=self._now(),
                score=label.score,
                embedding=vector.tolist(),
                applied_ts=None,
            )
            for turn in turns
            for label in (self._roster.labels(turn.utterance_id) if turn.utterance_id else [])
            if label.person_id != person.person_id
            and (vector := self._roster.vector(label.segment_id)) is not None
        ]
        await self._store.add(corrections)
        moved = {
            turn.turn_id: person.person_id for turn in turns if turn.person_id != person.person_id
        }
        if moved:
            await self._turns.correct_persons(moved)
        turn_ids = [turn.turn_id for turn in turns]
        self._bus.publish(
            SpeakerCorrected(
                ts=self._now(),
                turn_ids=turn_ids,
                person_id=person.person_id,
                display=display(person),
            )
        )
        logger.info(
            "Recorded {} speaker corrections of turns {} to {}",
            len(corrections),
            turn_ids,
            person.person_id,
        )
        return len(corrections)
