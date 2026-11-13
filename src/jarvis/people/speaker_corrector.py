import time
from collections.abc import Callable

from loguru import logger

from jarvis.contracts import SpeakerCorrection, TurnRecord
from jarvis.memory.person_store import OWNER
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.enrolment import Enrolment
from jarvis.people.roster import Roster


class SpeakerCorrector:
    """Records people's corrections of who spoke a turn.

    `correct` names the stored person who spoke a voiced turn and records one
    `SpeakerCorrection` for each segment of the turn's utterance that carries an embedding and a
    label of someone else: the segment's span, embedding and score, the attributed person (None
    for a temporary guest) and the corrected one. Time comes from `now`. The stored turn moves
    to the corrected person at once. The log line names the turn's earlier and new person.
    """

    def __init__(
        self,
        store: SpeakerCorrectionStore,
        roster: Roster,
        enrolment: Enrolment,
        turns: TurnLog,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._roster = roster
        self._enrolment = enrolment
        self._turns = turns
        self._now = now

    async def correct(self, said_by: str, turn: TurnRecord) -> int | None:
        """Records that the person named `said_by` spoke `turn`.

        Returns:
            The number of segments corrected, or None when nobody stored has that name.
        """
        person = await self._enrolment.named(said_by)
        if person is None:
            return None
        labels = self._roster.labels(turn.utterance_id) if turn.utterance_id else []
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
            for label in labels
            if label.person_id != person.person_id
            and (vector := self._roster.vector(label.segment_id)) is not None
        ]
        await self._store.add(corrections)
        if turn.person_id != person.person_id:
            await self._turns.correct_persons({turn.turn_id: person.person_id})
        logger.info(
            "Recorded {} speaker corrections of turn {} from {} to {}",
            len(corrections),
            turn.turn_id,
            turn.person_id or OWNER,
            person.person_id,
        )
        return len(corrections)
