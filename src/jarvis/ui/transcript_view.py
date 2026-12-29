from operator import is_
from typing import Any

from rich.padding import Padding
from rich.segment import Segment
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual.binding import Binding
from textual.events import Click
from textual.strip import Strip

from jarvis.ui.entry import Entry
from jarvis.ui.following_log import FollowingLog
from jarvis.ui.latex_text import MarkdownWords
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.row_texts import RowTexts
from jarvis.ui.terminal_text import clean
from jarvis.ui.tool_frame import look
from jarvis.ui.transcript import JARVIS, OWNER, Transcript
from jarvis.ui.transcript_printer import TranscriptPrinter
from jarvis.ui.turn_block import GAP, STAMP_WIDTH, TurnBlock

LABEL_WIDTH = 10
TOOL_INDENT = 4
MEASURE = 160
PEOPLE = (WARM, BRASS, "#a8b58a", "#b88a8a", "#9a8ab8", "#8ab8aa")


class TranscriptView(FollowingLog):
    """The transcript pane: draws the entries of a `Transcript`, kept for the whole session.

    A turn is a speaker label in a column of `LABEL_WIDTH` cells and the words beside it; a
    line that wraps continues under the words. His words awaiting their record draw dim, in full
    colour once System 1 has received them, and corrected spans draw bold brass. A tool call is a
    block under the turns: one line holding a glyph, the tool's name and its arguments cut to the
    pane width, and `toggle_tool` opens it to show the result below. The selected block, the
    latest at first, draws its glyph in brass; Tab and Shift+Tab move the selection over the
    blocks and Enter toggles the selected block. A click on a block selects and toggles it;
    `toggle_all_tools` opens every block, or collapses every block when all are open. Toggling
    keeps the scroll position.
    A blank line precedes a turn whose speaker differs from the previous entry and the first
    tool block after a turn; the blocks of one turn stay together.
    Jarvis's label draws steel and each person's label in the next colour of `PEOPLE`, in order
    of first appearance. Other lines draw dim. The pane follows the tail while scrolled to the
    bottom and holds its position while scrolled up. Every line renders at the pane's content
    width, the last width seen while the pane is hidden. `sync` draws what changed in the
    transcript: new entries at the tail, or the whole pane after a change above it.
    """

    DEFAULT_CSS = f"""
    TranscriptView {{
        width: 1fr; background: {BG}; color: {INK}; scrollbar-size: 1 1;
        scrollbar-background: {BG}; scrollbar-color: {INK_FAINT};
        scrollbar-color-hover: {INK_DIM}; scrollbar-color-active: {BRASS};
    }}
    TranscriptView:focus {{ background-tint: {BG} 0%; }}
    """

    BINDINGS = [
        Binding("enter", "toggle_tool", show=False),
        Binding("tab", "select_tool(1)", show=False),
        Binding("shift+tab", "select_tool(-1)", show=False),
    ]

    def __init__(self, conversation: Transcript | None = None, **kwargs: Any) -> None:
        super().__init__(wrap=True, markup=False, highlight=False, min_width=1, **kwargs)
        self.conversation = Transcript() if conversation is None else conversation
        self.printed: list[str] = []
        self._colors: dict[str, str] = {JARVIS: STEEL, OWNER: INK}
        self._width = 0
        self._drawn: list[Entry] = []
        self._selected: str | int | None = None
        self._open: set[str | int] = set()
        self._blocks: set[str | int] = set()
        self._rows = RowTexts()
        self._rows_stale = False
        self._shaded: tuple[int, int] | None = None

    def clear(self) -> "TranscriptView":
        """Clears the lines and the texts behind them."""
        self._rows.clear()
        super().clear()
        return self

    def shade_rows(self, rows: tuple[int, int] | None) -> None:
        """Shades the content cells of rows `rows` (first, last), or clears the shading for None."""
        if rows != self._shaded:
            self._shaded = rows
            self.refresh()

    def render_line(self, y: int) -> Strip:
        """Returns line `y` of the view, its content cells shaded inside the highlighted rows."""
        strip = super().render_line(y)
        row = y + int(self.scroll_offset.y)
        span = self._rows.span(row)
        if self._shaded is None or span is None:
            return strip
        if not self._shaded[0] <= row <= self._shaded[1]:
            return strip
        left, right = span
        cuts = [left, min(right, strip.cell_length)]
        before, inside, after = [*strip.divide(cuts), Strip([])][:3]
        band = Segment.apply_style(list(inside), post_style=Style(bgcolor=INK_FAINT))
        return Strip.join([before, Strip(band, inside.cell_length), after])

    def copy_text(self, first: int, last: int) -> str:
        """Returns the words of rows `first` to `last` with wrapped lines joined."""
        return self._rows.text(self.lines, self.app.console, first, last)

    def sync(self) -> None:
        """Draws the entries of the transcript as they are now."""
        entries = [
            entry for entry in self.conversation.entries if entry.state != "live" or entry.words
        ]
        for entry in entries:
            if entry.kind == "tool" and entry.key not in self._blocks:
                self._blocks.add(entry.key)
                self._selected = entry.key
        drawn = len(self._drawn)
        if drawn <= len(entries) and all(map(is_, self._drawn, entries)):
            for entry in entries[drawn:]:
                self._draw_entry(entry)
        else:
            self._replay(entries)

    def clear_entries(self) -> None:
        """Removes every entry and the state of its blocks."""
        self.conversation.clear()
        self._drawn.clear()
        self.printed.clear()
        self._selected = None
        self._open.clear()
        self._blocks.clear()
        self.clear()

    def add_turn(
        self,
        label: str,
        words: str | Text | MarkdownWords,
        span: tuple[float, float] | None = None,
        key: str = "",
        stamp: str | None = None,
    ) -> None:
        """Appends a turn, as `Transcript.add_turn`."""
        self.conversation.add_turn(label, words, span, key, stamp)
        self.sync()

    def add_tool(
        self, name: str, args: str, result: str, label: str = "", stamp: str | None = None
    ) -> int:
        """Appends a tool block, as `Transcript.add_tool`, and returns its key."""
        key = self.conversation.add_tool(name, args, result, label, stamp)
        self.sync()
        return key

    def set_tool_result(self, key: str | int, result: str, name: str | None = None) -> None:
        """Replaces the result of block `key`, and its name when `name` is given."""
        self.conversation.set_tool_result(key, result, name)
        self.sync()

    def add(self, words: str | Text, dim: bool = False) -> None:
        """Appends a line, which may span several terminal lines.

        A string draws in its speaker's colour, dim for a `dim` line; a `Text` keeps the styles
        it carries.
        """
        self.conversation.note(words, dim)
        self.sync()

    def toggle_tool(self) -> None:
        """Opens the selected block when it is collapsed and collapses it when it is open."""
        self._open ^= {self._selected} & self._blocks
        self._replay(list(self._drawn))

    def toggle_all_tools(self) -> None:
        """Opens every block, or collapses every block when all of them are open."""
        self._open = set() if self._blocks <= self._open else set(self._blocks)
        self._replay(list(self._drawn))

    def on_click(self, event: Click) -> None:
        """Selects and toggles the block whose first row is under the click."""
        row = event.y + int(self.scroll_offset.y)
        if not 0 <= row < len(self.lines) or not self._is_block_row(row):
            return
        block = sum(self._is_block_row(above) for above in range(row))
        self._selected = self._shown_blocks()[block]
        self.toggle_tool()

    def _is_block_row(self, row: int) -> bool:
        width = self._render_width() or 0
        glyph = max(width - MEASURE, 0) // 2 + LABEL_WIDTH + GAP
        return self.lines[row].text[glyph : glyph + 1] in ("▸", "▾")

    def select_tool(self, delta: int) -> None:
        """Moves the selection `delta` blocks along the blocks of the transcript."""
        blocks = self._shown_blocks()
        if self._selected in blocks:
            self._selected = blocks[(blocks.index(self._selected) + delta) % len(blocks)]
            self._replay(list(self._drawn))

    def _shown_blocks(self) -> list[str | int]:
        return [entry.key for entry in self._drawn if entry.kind == "tool"]

    def action_toggle_tool(self) -> None:
        """Toggles the selected block."""
        self.toggle_tool()

    def action_select_tool(self, delta: int) -> None:
        """Moves the selection `delta` blocks."""
        self.select_tool(delta)

    def _draw_entry(self, entry: Entry) -> None:
        self._drawn.append(entry)
        match entry.kind:
            case "turn":
                self._show_turn(entry.label, _words(entry), entry.stamp)
            case "tool":
                self._show_tool(entry)
            case "line":
                text = (
                    _clean_text(entry.words)
                    if isinstance(entry.words, Text)
                    else Text(clean(entry.words), style=_line_style(entry.words, entry.dim))
                )
                self.printed.append(text.plain)
                self._write_measured(text, text)

    def _replay(self, entries: list[Entry]) -> None:
        self._drawn = []
        self.printed.clear()

        def draw() -> None:
            for entry in entries:
                self._draw_entry(entry)

        self.redraw(draw)

    def _show_tool(self, entry: Entry) -> None:
        args, result = clean(entry.args), clean(entry.result)
        expanded = entry.key in self._open
        glyph = "▾" if expanded else "▸"
        title, mark, color = look(entry.name, args, result)
        if self._turn_precedes(entry.label):
            self.write(Text(""), width=self._render_width())
        if entry.label:
            self.printed.append(f"{entry.label}:")
        head = Text(no_wrap=True, overflow="ellipsis")
        head.append(f"{glyph} ", style=BRASS if entry.key == self._selected else INK_DIM)
        head.append(f"{mark} ", style=color)
        head.append(title, style=INK_DIM)
        self.printed.append(f"{glyph} {entry.name}({args})")
        self._write_measured(
            self._tool_row(head, label=entry.label, stamp=entry.stamp),
            head,
            LABEL_WIDTH + GAP,
            STAMP_WIDTH + 1,
        )
        if expanded:
            shown = result or "(no result)"
            self.printed.append(shown)
            body = Text(shown, style=INK_DIM)
            self._write_measured(
                self._tool_row(body, TOOL_INDENT),
                body,
                LABEL_WIDTH + GAP + TOOL_INDENT,
                STAMP_WIDTH + 1,
            )

    def _write_measured(
        self, renderable: Any, words: Any, offset: int = 0, reserved: int = 0
    ) -> None:
        """Writes `renderable` in a column of at most `MEASURE` cells, centred in the pane.

        The `words` of the block start `offset` cells into the column and stop `reserved` cells
        before its end; `copy_text` returns them.
        """
        width = self._render_width()
        left = 0
        if width:
            left = max(width - MEASURE, 0) // 2
            right = max(width - MEASURE, 0) - left
            renderable = Padding(renderable, (0, right, 0, left))
        first = len(self.lines)
        self.write(renderable, width=width, expand=True)
        self._rows_stale |= not self._size_known
        if self._size_known:
            self._rows.add(
                first,
                len(self.lines) - first,
                words,
                left + offset,
                left + min(MEASURE, width or MEASURE) - reserved,
            )

    def _tool_row(self, text: Text, indent: int = 0, label: str = "", stamp: str = "") -> Table:
        grid = Table.grid(expand=True, padding=(0, 2, 0, 0))
        grid.add_column(width=LABEL_WIDTH)
        if indent:
            grid.add_column(width=indent - 2)
        grid.add_column(ratio=1, overflow="fold", no_wrap=text.no_wrap)
        name = Text(label, style=f"bold {self._color(label)}", no_wrap=True, end="")
        name.truncate(LABEL_WIDTH, overflow="ellipsis", pad=True)
        grid.add_column(width=STAMP_WIDTH - 1, justify="right")
        grid.add_row(
            name,
            *([""] if indent else []),
            text,
            Text(stamp, style=INK_DIM, no_wrap=True),
        )
        return grid

    def _show_turn(self, label: str, text: Text | MarkdownWords, stamp: str = "") -> None:
        if self._turn_precedes(label):
            self.write(Text(""), width=self._render_width())
        self.printed.append(f"{label}: {text.plain}" if label else text.plain)
        block = TurnBlock(label, self._color(label), text, LABEL_WIDTH, stamp)
        self._write_measured(block, text, LABEL_WIDTH + GAP, STAMP_WIDTH if stamp else 0)

    def _turn_precedes(self, label: str) -> bool:
        """Tells whether a blank line separates the latest entry from the one before it.

        A turn with a `label` follows the entry above after a blank line; a tool line (no
        `label`) and a continuation turn (empty `label`) sit tight under the entry above.
        """
        return bool(label) and len(self._drawn) >= 2

    def on_resize(self) -> None:
        """Redraws every line at the pane's content width, again once the layout has settled."""
        self._rewrap()
        self.call_after_refresh(self._rewrap)

    def _rewrap(self) -> None:
        width = self.scrollable_content_region.width
        if width and (width != self._width or self._rows_stale):
            self._width = width
            self._rows_stale = False
            self._replay(list(self._drawn))

    def column(self) -> tuple[int, int]:
        """Returns the left offset and the width of the column the turns draw in.

        The column is at most `MEASURE` cells wide and centred in the pane.
        """
        width = self._render_width() or MEASURE
        return max(width - MEASURE, 0) // 2, min(width, MEASURE)

    def _render_width(self) -> int | None:
        """Returns the pane's content width, the last one seen while the pane is hidden."""
        self._width = self.scrollable_content_region.width or self._width
        return self._width or None

    def _color(self, label: str) -> str:
        if label.startswith("Core "):
            return BRASS
        if label not in self._colors:
            self._colors[label] = PEOPLE[(len(self._colors) - 1) % len(PEOPLE)]
        return self._colors[label]


def _words(entry: Entry) -> Text | MarkdownWords:
    """Returns the words of a turn: dim until System 1 has them, corrected spans bold brass."""
    words = entry.words
    if isinstance(words, str) and entry.corrections:
        marked = Text(style=INK)
        for style, piece in TranscriptPrinter().segments(words, list(entry.corrections)):
            marked.append(piece, style=f"bold {BRASS}" if style else None)
        words = marked
    if isinstance(words, str):
        return Text(clean(words), style=INK_DIM if entry.state == "provisional" else INK)
    if isinstance(words, Text):
        return _clean_text(words)
    return words


def _clean_text(text: Text) -> Text:
    plain = clean(text.plain)
    return text if plain == text.plain else Text(plain, style=text.style)


def _line_style(line: str, dim: bool) -> str:
    if dim:
        return INK_DIM
    if line.startswith(("You:", "> ")):
        return WARM
    if line.startswith("Jarvis:"):
        return STEEL
    return INK_DIM
