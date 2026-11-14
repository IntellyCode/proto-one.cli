from collections.abc import Iterator

from rich.console import Console, ConsoleOptions
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from jarvis.ui.palette import BRASS, INK, INK_DIM, INK_FAINT, WARM
from jarvis.ui.pulse_card import PulseCard

BODY_LINES = 3
GAP = 2


class PulseCardView:
    """The Rich renderable of one pulse card, as wide as the cell it is placed in.

    The head row carries the bold title and the dim model on the left and the last run at the
    right edge. The unfolded card continues with the sentence `now` and the dim `why`, wrapped at
    the card's width and held to `BODY_LINES` lines, with an ellipsis closing a longer text. Every
    unfolded card is `BODY_LINES + 1` lines tall and a folded card is its head row alone. A bar in
    the card's border colour runs down its left side.
    """

    def __init__(self, card: PulseCard, folded: bool) -> None:
        self._card = card
        self._folded = folded

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> Iterator[Segment]:
        width = options.max_width
        inner = max(width - 2, 1)
        bar_style = console.get_style(BRASS if self._card.active else INK_FAINT)
        lines = [self._head(inner)]
        if not self._folded:
            body = self._body(console, inner)
            lines += body + [Text()] * (BODY_LINES - len(body))
        for line in lines:
            yield Segment("▎ ", bar_style)
            line.truncate(inner, pad=True)
            yield from line.render(console)
            yield Segment.line()

    def _head(self, inner: int) -> Text:
        card = self._card
        last = Text(card.last, style=INK_DIM, no_wrap=True)
        room = max(inner - last.cell_len - GAP, 1)
        left = Text(no_wrap=True)
        left.append(card.title, style=f"bold {WARM}")
        if card.model and not self._folded:
            left.append("  " + card.model, style=INK_DIM)
        left.truncate(room, overflow="ellipsis")
        head = Text(no_wrap=True)
        head.append_text(left)
        head.append(" " * max(inner - left.cell_len - last.cell_len, GAP))
        head.append_text(last)
        return head

    def _body(self, console: Console, inner: int) -> list[Text]:
        rows: list[Text] = []
        for text, style in ((self._card.now, INK), (self._card.why, INK_DIM)):
            if text:
                wrapped = Text(text, style=Style.parse(style)).wrap(console, inner)
                rows += list(wrapped)
        if len(rows) > BODY_LINES:
            rows = rows[:BODY_LINES]
            last = rows[-1]
            last.rstrip()
            last.truncate(max(inner - 1, 1))
            last.append("…")
        return rows
