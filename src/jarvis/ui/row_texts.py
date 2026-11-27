from typing import NamedTuple

from rich.console import Console, RenderableType
from textual.strip import Strip

UNWRAPPED = 10_000


class _Block(NamedTuple):
    first: int
    count: int
    words: RenderableType
    left: int
    right: int


class RowTexts:
    """The logical text behind the rows of a log, kept per written block.

    `add` records a block: the rows it occupies, its `words` and the columns, `left` to `right`,
    that hold the words. `text` returns the words of a range of rows: the rows a paragraph wraps
    over join into one line with single spaces, line and paragraph breaks stay, and labels, times
    and margins are left out. A blank row between two blocks becomes a blank line between their
    texts.
    """

    def __init__(self) -> None:
        self._blocks: list[_Block] = []

    def clear(self) -> None:
        """Forgets every block."""
        self._blocks.clear()

    def add(self, first: int, count: int, words: RenderableType, left: int, right: int) -> None:
        """Records `count` rows from `first` holding `words` in columns `left` to `right`."""
        self._blocks.append(_Block(first, count, words, left, right))

    def span(self, row: int) -> tuple[int, int] | None:
        """Returns the columns `left`, `right` holding the words on `row`, None outside a block."""
        for block in self._blocks:
            if block.first <= row < block.first + block.count:
                return block.left, block.right
        return None

    def text(self, lines: list[Strip], console: Console, first: int, last: int) -> str:
        """Returns the words of rows `first` to `last` inclusive."""
        pieces: list[str] = []
        previous_end: int | None = None
        for block in self._blocks:
            end = block.first + block.count
            if end <= first or block.first > last:
                continue
            body = self._block_text(block, lines, console, first, last)
            if body:
                gap = "\n" * (1 + (previous_end is not None and block.first > previous_end))
                pieces.append(gap + body if pieces else body)
            previous_end = end
        return "".join(pieces)

    def _block_text(
        self, block: _Block, lines: list[Strip], console: Console, first: int, last: int
    ) -> str:
        rows = [
            lines[row].text[block.left : block.right].rstrip()
            for row in range(block.first, block.first + block.count)
        ]
        wide = console.options.update(width=UNWRAPPED)
        logical = [
            "".join(segment.text for segment in line).rstrip()
            for line in console.render_lines(block.words, wide, pad=False)
        ]
        paragraphs: list[list[int]] = []
        row = 0
        for line in logical:
            target = len("".join(line.split()))
            paragraph = []
            seen = 0
            while row < len(rows) and (not paragraph or seen < target):
                paragraph.append(row)
                seen += len("".join(rows[row].split()))
                row += 1
            paragraphs.append(paragraph)
        if row < len(rows):
            paragraphs.append(list(range(row, len(rows))))
        picked = []
        for paragraph in paragraphs:
            chosen = [
                rows[index] for index in paragraph if first <= block.first + index <= last
            ]
            if chosen:
                picked.append(" ".join([chosen[0].rstrip(), *(c.strip() for c in chosen[1:])]))
        return "\n".join(picked)
