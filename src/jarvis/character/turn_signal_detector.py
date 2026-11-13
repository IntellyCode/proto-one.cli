import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import TurnRecord, TurnRecorded, TurnSignal
from jarvis.memory.embedder import Embedder
from jarvis.memory.personality_store import PersonalityStore
from jarvis.memory.turn_log import TurnLog

ENGAGED_MIN_COSINE = 0.6
ENGAGED_MIN_WORDS = 6
JOKE_CLAUSE_COMPLETE = 1.0


class TurnSignalDetector:
    """Detects the owner's signals on each recorded turn and labels humour attempts.

    An interrupted assistant turn gets `interruption`. A user turn gets `engaged_followup` when
    it has at least `ENGAGED_MIN_WORDS` words and embeds at cosine `ENGAGED_MIN_COSINE` or more
    to the assistant turn before it, at the cosine as confidence.

    The humour attempts of the assistant turn before a user turn are labelled `missed` when the
    turn was interrupted inside the joke clause, and `neutral` in every other case. An interruption
    inside
    the joke clause is an interruption fraction below `JOKE_CLAUSE_COMPLETE` in the clause whose
    index is one of the turn's `humour_clause_indices`, so playback stopped within a clause that
    carries an attempt; a cut in a later clause, or at a clause boundary, leaves the attempt
    neutral. The detector holds the latest assistant record it reads on the bus, so the clause
    fields reach the label. An engaged follow-up stays `neutral` here and the appraisal labels it
    `landed` when the owner plays along.

    Turns spoken off the record are left out.
    """

    def __init__(
        self,
        bus: EventBus,
        turns: TurnLog,
        personality: PersonalityStore,
        embedder: Embedder,
    ) -> None:
        self._bus = bus
        self._turns = turns
        self._personality = personality
        self._embedder = embedder
        self._assistant: dict[str, TurnRecord] = {}

    async def run(self) -> None:
        """Detects the signals of every `TurnRecorded` turn."""
        subscription = self._bus.subscribe(TurnRecorded)
        try:
            async for event in subscription:
                await self.detect(event.record)
        finally:
            subscription.close()

    async def detect(self, record: TurnRecord) -> None:
        """Stores the signals of `record` and labels the humour attempts it answers."""
        if record.off_record:
            return
        if record.speaker == "assistant":
            self._assistant[record.conversation_id] = record
            if record.was_interrupted:
                await self._personality.append_signals(
                    [_signal(record, "interruption", 1.0, "turn_fields")]
                )
            return
        previous = [
            turn
            for turn in await self._turns.on_record(record.conversation_id)
            if turn.speaker == "assistant" and turn.t_start < record.t_start
        ]
        before = previous[-1] if previous else None
        cached = self._assistant.get(record.conversation_id)
        if before is not None and cached is not None and cached.turn_id == before.turn_id:
            before = cached
        signals = []
        if before is not None and len(record.text.split()) >= ENGAGED_MIN_WORDS:
            vectors = await self._embedder.documents([before.text, record.text])
            cosine = float(np.dot(vectors[0], vectors[1]))
            if cosine >= ENGAGED_MIN_COSINE:
                signals.append(_signal(record, "engaged_followup", cosine, "embedding"))
        if signals:
            await self._personality.append_signals(signals)
        if before is not None and before.humour_types:
            outcome = _outcome(before)
            await self._personality.label_attempts(before.turn_id, outcome)
            logger.info("Humour attempt in {} {}", before.turn_id, outcome)


def _signal(record: TurnRecord, name: str, confidence: float, detector: str) -> TurnSignal:
    return TurnSignal(
        turn_id=record.turn_id,
        signal=name,
        confidence=confidence,
        detector=detector,
        ts=record.created_ts,
    )


def _inside_joke_clause(before: TurnRecord) -> bool:
    """Returns whether the interruption stopped inside a clause carrying a humour attempt.

    `interrupted_at_fraction` is the fraction of the cut clause that played. A value below
    `JOKE_CLAUSE_COMPLETE` means playback stopped within that clause; it counts as inside the
    joke clause when `interrupted_clause_index` is one of `humour_clause_indices`.
    """
    fraction = before.interrupted_at_fraction
    if fraction is None or fraction >= JOKE_CLAUSE_COMPLETE:
        return False
    index = before.interrupted_clause_index
    return index is not None and index in before.humour_clause_indices


def _outcome(before: TurnRecord) -> str:
    return "missed" if before.was_interrupted and _inside_joke_clause(before) else "neutral"
