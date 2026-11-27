from rich.console import Console, ConsoleOptions, RenderableType, RenderResult
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from jarvis.ui.palette import INK_DIM

GAP = 2
STAMP_WIDTH = 6


class TurnBlock:
    """One turn of the transcript: the speaker label in a column and the words beside it.

    The label sits in a column of `label_width` cells on the first line; the words wrap in the
    column to its right and continue under themselves. With `stamp` set, the dim time closes the
    first line at the right edge.
    """

    def __init__(
        self,
        label: str,
        color: str,
        words: RenderableType,
        label_width: int,
        stamp: str = "",
    ) -> None:
        self._label = label
        self._color = color
        self._words = words
        self._label_width = label_width
        self._stamp = stamp

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        lead = self._label_width + GAP
        reserved = STAMP_WIDTH if self._stamp else 0
        room = max(options.max_width - lead - reserved, 1)
        inner = options.update(width=room, height=None)
        label = Text(self._label, style=f"bold {self._color}", no_wrap=True, end="")
        label.truncate(self._label_width, overflow="ellipsis", pad=True)
        empty = isinstance(self._words, Text) and not self._words.plain
        lines = (
            [[Segment(" " * room)]] if empty
            else console.render_lines(self._words, inner, pad=True)
        )
        for index, line in enumerate(lines):
            if index == 0:
                yield from console.render(label, options.update(width=self._label_width))
            else:
                yield Segment(" " * self._label_width)
            yield Segment(" " * GAP)
            yield from line
            if self._stamp:
                stamp = " " * STAMP_WIDTH
                if index == 0:
                    stamp = f" {self._stamp:>{STAMP_WIDTH - 1}}"
                yield Segment(stamp, Style(color=INK_DIM))
            yield Segment.line()
