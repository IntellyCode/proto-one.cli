import re

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import TurnRecord, TurnRecorded, TurnSignal
from jarvis.memory.embedder import Embedder
from jarvis.memory.personality_store import PersonalityStore
from jarvis.memory.turn_log import TurnLog

TEXT_CUES = {
    "praise": re.compile(
        r"\b(thanks|thank you|great|perfect|nice|well done|good job|brilliant|excellent|"
        r"spot on|happy with|love (it|that)|exactly)\b",
        re.IGNORECASE,
    ),
    "frustration": re.compile(
        r"\b(that's wrong|that is wrong|not what i (asked|said|meant)|you keep|annoying|"
        r"useless|ugh|come on|forget it)\b",
        re.IGNORECASE,
    ),
    "challenge": re.compile(
        r"\b(are you sure|really\?|how do you know|why do you think|says who|i doubt|"
        r"i don't think so|source\?)",
        re.IGNORECASE,
    ),
    "repair_request": re.compile(
        r"\b(come again|pardon|say that again|repeat that|i didn't (get|catch) (that|it)|"
        r"what do you mean|sorry\?|what\?)",
        re.IGNORECASE,
    ),
    "disengaged": re.compile(r"^\W*(ok|okay|fine|sure|hm+|mm+|right|whatever)\W*$", re.IGNORECASE),
}
LAUGHTER = re.compile(
    r"\b(ha(ha)+|lol|that's funny|so funny|hilarious|made me laugh|good one)\b", re.IGNORECASE
)
BE_SERIOUS = re.compile(r"\b(be serious|not funny|no jokes)\b", re.IGNORECASE)
TEXT_LAUGHTER_CONFIDENCE = 0.5
ENGAGED_MIN_COSINE = 0.6
ENGAGED_MIN_WORDS = 6


class TurnSignalDetector:
    """Detects the owner's signals on each recorded turn, in code, and labels humour attempts.

    A user turn gets `praise`, `frustration`, `challenge`, `repair_request` and `disengaged` from
    text cues at confidence 1.0, `laughter` from text cues at confidence 0.5, and
    `engaged_followup` when it has at least `ENGAGED_MIN_WORDS` words and embeds at cosine
    `ENGAGED_MIN_COSINE` or more to the assistant turn before it, at the cosine as confidence. An
    interrupted assistant turn gets `interruption`. The humour attempts of the assistant turn
    before a user turn are labelled `landed` on laughter, `missed` on a repair request, a request
    to be serious or an interrupted joke turn, and `neutral` otherwise.
    """

    def __init__(
        self, bus: EventBus, turns: TurnLog, personality: PersonalityStore, embedder: Embedder
    ):
        self._bus = bus
        self._turns = turns
        self._personality = personality
        self._embedder = embedder

    async def run(self):
        """Detects the signals of every `TurnRecorded` turn."""
        subscription = self._bus.subscribe(TurnRecorded)
        async for event in subscription:
            await self.detect(event.record)

    async def detect(self, record: TurnRecord):
        """Stores the signals of `record` and labels the humour attempts it answers."""
        if record.speaker == "assistant":
            if record.was_interrupted:
                await self._personality.append_signals(
                    [_signal(record, "interruption", 1.0, "turn_fields")]
                )
            return
        previous = [
            turn
            for turn in await self._turns.conversation(record.conversation_id)
            if turn.speaker == "assistant" and turn.t_start < record.t_start
        ]
        before = previous[-1] if previous else None
        signals = [
            _signal(record, name, 1.0, "text_cues")
            for name, pattern in TEXT_CUES.items()
            if pattern.search(record.text)
        ]
        if LAUGHTER.search(record.text):
            signals.append(_signal(record, "laughter", TEXT_LAUGHTER_CONFIDENCE, "text_cues"))
        if before is not None and len(record.text.split()) >= ENGAGED_MIN_WORDS:
            vectors = await self._embedder.documents([before.text, record.text])
            cosine = float(np.dot(vectors[0], vectors[1]))
            if cosine >= ENGAGED_MIN_COSINE:
                signals.append(_signal(record, "engaged_followup", cosine, "embedding"))
        if signals:
            await self._personality.append_signals(signals)
        if before is not None and before.humour_types:
            outcome = _outcome({signal.signal for signal in signals}, record, before)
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


def _outcome(signals: set[str], record: TurnRecord, before: TurnRecord) -> str:
    if "laughter" in signals:
        return "landed"
    if "repair_request" in signals or BE_SERIOUS.search(record.text) or before.was_interrupted:
        return "missed"
    return "neutral"
