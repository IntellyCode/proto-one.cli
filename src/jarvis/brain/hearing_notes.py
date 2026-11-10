import re

from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.contracts import FinalTranscript, SignalLine
from jarvis.signals.signal_renderer import SignalRenderer

LETTERS = re.compile(r"[\w'’-]+")
RENDERER = SignalRenderer()


class HearingNotes:
    """Which words of the latest final transcript were heard poorly.

    `run()` follows the bus and keeps the latest `FinalTranscript`. Each word is one `Word` from
    `audio.words.words_from_tokens`, and it is heard poorly when its mean token confidence is
    below `unsure_confidence`. `annotate()` adds a `[Hearing]` line naming those words to the
    context of a turn of that transcript's utterance.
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

    def unsure(self, utterance_id: str | None) -> list[str]:
        """Returns the words heard poorly in the final transcript of `utterance_id`, in order."""
        final = self._final
        if final is None or final.utterance_id != utterance_id:
            return []
        heard = [(" ".join(LETTERS.findall(word.text)), word.confidence) for word in final.words]
        return [word for word, confidence in heard if word and confidence < self._unsure]

    def annotate(self, context: TurnContext, utterance_id: str | None) -> TurnContext:
        """Returns `context` with a `[Hearing]` line when the utterance holds words heard poorly."""
        words = self.unsure(utterance_id)
        if not words:
            return context
        text = "heard poorly: " + ", ".join(f'"{word}"' for word in words)
        line = RENDERER.render([SignalLine(tag="Hearing", label=None, text=text)])
        return context.model_copy(
            update={"text": "\n".join(part for part in (context.text, line) if part)}
        )
