from jarvis.brain.exchange import Exchange
from jarvis.contracts import SignalLine
from jarvis.signals.signal_renderer import SignalRenderer

RENDERER = SignalRenderer()


class SaidLine:
    """One `[Said aloud]` line of a query and where it stands.

    It holds its exchange, its index in the exchange's `said` lines, its position `at` in the
    conversation's lines and the `line` text; `index` None marks a cut query that said nothing.
    """

    def __init__(self, exchange: Exchange, index: int | None, at: int | None, line: str | None):
        self.exchange = exchange
        self.index = index
        self.at = at
        self.line = line

    def set_heard(self, text: str, lines: list[str]):
        """Sets the line to `text` in the exchange and in `lines`.

        `lines` changes while `lines[at]` still holds the line. The line leaves both when
        `text` has no words.
        """
        if self.index is None:
            return
        at = self.at
        held = at is not None and at < len(lines) and lines[at] == self.line
        if text.strip():
            heard = RENDERER.render([SignalLine(tag="Said aloud", label=None, text=text)])
            self.exchange.said[self.index] = heard
            if held:
                lines[at] = heard
        else:
            del self.exchange.said[self.index]
            if held:
                del lines[at]
