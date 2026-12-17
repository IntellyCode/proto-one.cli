from typing import Any

from jarvis.brain.sentences import Sentences
from jarvis.brain.speak_stream import SpeakStream
from jarvis.brain.speech_line import SpeechLine

PARAGRAPH = "\n\n"


class SpeakCall:
    """One `speak` call in the stream: its ledger line and the sentences of its text.

    `feed()` takes the next fragment of the call's input and returns the sentences it completes;
    the fragment that ends the `text` string also returns the last sentence, which ends in a
    paragraph break. `finish()` takes the complete input at the call's end and returns whatever
    sentences remain, the last one ending in a paragraph break. `units()` returns the sentences
    of a text given whole, the last one ending in a paragraph break.
    """

    def __init__(self, line: SpeechLine) -> None:
        self.line = line
        self._stream = SpeakStream()
        self._sentences = Sentences()
        self._ended = False

    @property
    def written(self) -> str:
        """Returns the text of the call that has arrived so far."""
        return self._stream.written

    def feed(self, partial_json: str) -> list[str]:
        """Returns the sentences the input fragment `partial_json` completes."""
        sentences = self._sentences.feed(self._stream.feed(partial_json))
        if self._stream.closed:
            sentences += self._end()
        return sentences

    def finish(self, args: dict[str, Any]) -> list[str]:
        """Returns the sentences left once the call's complete input `args` has arrived."""
        rest, _ = self._stream.finish(args)
        return [*self._sentences.feed(rest), *self._end()]

    def units(self, text: str) -> list[str]:
        """Returns the sentences of `text`, the last one ending in a paragraph break."""
        return [*self._sentences.feed(text.rstrip()), *self._end()]

    def _end(self) -> list[str]:
        if self._ended:
            return []
        self._ended = True
        sentences = self._sentences.flush()
        if sentences:
            sentences[-1] = sentences[-1].rstrip() + PARAGRAPH
        return sentences
