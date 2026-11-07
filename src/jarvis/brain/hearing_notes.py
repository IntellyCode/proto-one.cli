import re

from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.contracts import FinalTranscript

END = "</jarvis-context>"
LETTERS = re.compile(r"[\w'’-]+")


class HearingNotes:
    """Which words of the latest final transcript were heard poorly.

    `run()` follows the bus and keeps the latest `FinalTranscript`. A word is the run of tokens
    from one that opens with a space up to the next such token, and it is heard poorly when its
    lowest token confidence is below `unsure_confidence`. `annotate()` adds a `[hearing]` section
    naming those words to the context of the turn whose text is that transcript's.
    """

    def __init__(self, bus: EventBus, unsure_confidence: float):
        self._bus = bus
        self._unsure = unsure_confidence
        self._final: FinalTranscript | None = None
        self._subscription: Subscription | None = None

    async def run(self):
        """Keeps the latest final transcript until cancelled."""
        self._subscription = self._bus.subscribe(FinalTranscript)
        try:
            async for final in self._subscription:
                self._final = final
        finally:
            self._subscription.close()

    def unsure(self, text: str) -> list[str]:
        """Returns the words heard poorly in the final transcript of `text`, in spoken order."""
        final = self._final
        if final is None or final.text != text:
            return []
        words: list[tuple[str, float]] = []
        for token in final.tokens:
            if token.text.startswith(" ") or not words:
                words.append((token.text, token.confidence))
            else:
                piece, confidence = words[-1]
                words[-1] = (piece + token.text, min(confidence, token.confidence))
        heard = [(" ".join(LETTERS.findall(word)), conf) for word, conf in words]
        return [word for word, confidence in heard if word and confidence < self._unsure]

    def annotate(self, context: TurnContext, text: str) -> TurnContext:
        """Returns `context` with a `[hearing]` section when `text` holds words heard poorly."""
        words = self.unsure(text)
        if not words:
            return context
        line = "[hearing] heard poorly: " + ", ".join(f'"{word}"' for word in words)
        return context.model_copy(update={"text": context.text.replace(END, f"{line}\n{END}")})
