from collections.abc import Callable
from datetime import datetime
from typing import Any

from rich.padding import Padding
from rich.segment import Segment
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual.binding import Binding
from textual.events import Click
from textual.strip import Strip

from jarvis.ui.following_log import FollowingLog
from jarvis.ui.latex_text import MarkdownWords
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.row_texts import RowTexts
from jarvis.ui.terminal_text import clean
from jarvis.ui.tool_frame import look
from jarvis.ui.turn_block import GAP, STAMP_WIDTH, TurnBlock

LABEL_WIDTH = 10
TOOL_INDENT = 4
MEASURE = 160
OWNER = "You"
JARVIS = "Jarvis"
JOIN_GAP_S = 5.0
PEOPLE = (WARM, BRASS, "#a8b58a", "#b88a8a", "#9a8ab8", "#8ab8aa")


class TranscriptView(FollowingLog):
    """The transcript pane: the lines of the session, in order, kept for the whole session.

    A turn is a speaker label in a column of `LABEL_WIDTH` cells and the words beside it; a
    line that wraps continues under the words. A voice turn with a time span extends the latest
    entry when that entry is a turn of the same speaker label that ended less than `JOIN_GAP_S`
    seconds before the new turn starts; the entry then shows the words joined with a space.
    A provisional turn, the words of an utterance System 1 has started a reply on, draws dim under
    its label, in full colour once System 1 has received them, and gives way in place to the
    recorded turn of the same utterance or leaves on a withdrawal. Jarvis's reply in progress
    shows as an entry of its own under his label (`show_reply`): it grows with each clause,
    stays through a withdrawal of provisional turns, and gives way in place to the recorded turn
    that names its utterance.
    A tool call is a block under the turns: one line holding a glyph, the tool's name and its
    arguments cut to the pane width, and `toggle_tool` opens it to show the result below. The
    selected block, the latest at first, draws its glyph in brass; Tab and Shift+Tab move the
    selection over the blocks and Enter toggles the selected block. A click on a block selects
    and toggles it; `toggle_all_tools` opens every block, or collapses every block when all are
    open. Toggling keeps the scroll position.
    A blank line precedes a turn whose speaker differs from the previous entry and the first
    tool block after a turn; the blocks of one turn stay together.
    Jarvis's label draws steel and each person's label
    in the next colour of `PEOPLE`, in order of first appearance. `relabel` redraws the pane with
    a new speaker label on the turns it names. Other lines draw dim. The pane
    follows the tail while scrolled to the bottom and holds its position while scrolled up. Every
    line renders at the pane's content width, the last width seen while the pane is hidden.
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

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(wrap=True, markup=False, highlight=False, min_width=1, **kwargs)
        self.printed: list[str] = []
        self._colors: dict[str, str] = {JARVIS: STEEL, OWNER: INK}
        self._width = 0
        self._entries: list[tuple[Any, ...]] = []
        self._selected: int | None = None
        self._next_tool = 0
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

    def add_tool(
        self, name: str, args: str, result: str, label: str = "", stamp: str | None = None
    ) -> int:
        """Appends the collapsed block of the tool call `name` with its `args` and `result`.

        The new block becomes the selected one; the call returns its number. A `label` names the
        speaker of a block that opens a turn and stands in the label column of its first row,
        where the dim `stamp` closes the row at the right edge (the current `HH:MM` when None).
        """
        stamp = (datetime.now().strftime("%H:%M") if stamp is None else stamp) if label else ""
        self._selected = self._next_tool
        self._next_tool += 1
        self._entries.append(("tool", self._selected, name, args, result, False, label, stamp))
        self._show_tool(self._entries[-1])
        return self._selected

    def set_tool_result(self, number: int, result: str, name: str | None = None) -> None:
        """Replaces the result of block `number`, and its name when `name` is given, and redraws."""
        for index, held in enumerate(self._entries):
            if held[:2] == ("tool", number):
                self._entries[index] = (
                    *held[:2],
                    held[2] if name is None else name,
                    held[3],
                    result,
                    *held[5:],
                )
        self._replay(lambda label, _: label)

    def remove_tool(self, number: int) -> None:
        """Removes block `number` and redraws."""
        kept = [entry for entry in self._entries if entry[:2] != ("tool", number)]
        if len(kept) != len(self._entries):
            self._entries = kept
            self._replay(lambda label, _: label)

    def toggle_tool(self) -> None:
        """Opens the selected block when it is collapsed and collapses it when it is open."""
        for index, entry in enumerate(self._entries):
            if entry[:2] == ("tool", self._selected):
                self._entries[index] = (*entry[:5], not entry[5], *entry[6:])
        self._replay(lambda label, _: label)

    def toggle_all_tools(self) -> None:
        """Opens every block, or collapses every block when all of them are open."""
        tools = [entry for entry in self._entries if entry[0] == "tool"]
        opened = not all(entry[5] for entry in tools)
        self._entries = [
            (*entry[:5], opened, *entry[6:]) if entry[0] == "tool" else entry
            for entry in self._entries
        ]
        self._replay(lambda label, _: label)

    def on_click(self, event: Click) -> None:
        """Selects and toggles the block whose first row is under the click."""
        row = event.y + int(self.scroll_offset.y)
        if not 0 <= row < len(self.lines) or not self._is_block_row(row):
            return
        self._selected = sum(self._is_block_row(above) for above in range(row))
        self.toggle_tool()

    def _is_block_row(self, row: int) -> bool:
        width = self._render_width() or 0
        glyph = max(width - MEASURE, 0) // 2 + LABEL_WIDTH + GAP
        return self.lines[row].text[glyph : glyph + 1] in ("▸", "▾")

    def select_tool(self, delta: int) -> None:
        """Moves the selection `delta` blocks along the blocks of the transcript."""
        tools = [entry[1] for entry in self._entries if entry[0] == "tool"]
        if self._selected in tools:
            self._selected = tools[(tools.index(self._selected) + delta) % len(tools)]
            self._replay(lambda label, _: label)

    def action_toggle_tool(self) -> None:
        """Toggles the selected block."""
        self.toggle_tool()

    def action_select_tool(self, delta: int) -> None:
        """Moves the selection `delta` blocks."""
        self.select_tool(delta)

    def _show_tool(self, entry: tuple[Any, ...]) -> None:
        _, number, name, args, result, expanded, label, stamp = entry
        args, result = clean(args), clean(result)
        glyph = "▾" if expanded else "▸"
        title, mark, color = look(name, args, result)
        if self._turn_precedes(label or None):
            self.write(Text(""), width=self._render_width())
        if label:
            self.printed.append(f"{label}:")
        head = Text(no_wrap=True, overflow="ellipsis")
        head.append(f"{glyph} ", style=BRASS if number == self._selected else INK_DIM)
        head.append(f"{mark} ", style=color)
        head.append(title, style=INK_DIM)
        self.printed.append(f"{glyph} {name}({args})")
        self._write_measured(
            self._tool_row(head, label=label, stamp=stamp), head, LABEL_WIDTH + GAP,
            STAMP_WIDTH + 1,
        )
        if expanded:
            shown = result or "(no result)"
            self.printed.append(shown)
            body = Text(shown, style=INK_DIM)
            self._write_measured(
                self._tool_row(body, TOOL_INDENT), body, LABEL_WIDTH + GAP + TOOL_INDENT,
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
                first, len(self.lines) - first, words, left + offset,
                left + min(MEASURE, width or MEASURE) - reserved,
            )

    def _tool_row(
        self, text: Text, indent: int = 0, label: str = "", stamp: str = ""
    ) -> Table:
        grid = Table.grid(expand=True, padding=(0, 2, 0, 0))
        grid.add_column(width=LABEL_WIDTH)
        if indent:
            grid.add_column(width=indent - 2)
        grid.add_column(ratio=1, overflow="fold", no_wrap=text.no_wrap)
        name = Text(label, style=f"bold {self._color(label)}", no_wrap=True, end="")
        name.truncate(LABEL_WIDTH, overflow="ellipsis", pad=True)
        grid.add_column(width=STAMP_WIDTH - 1, justify="right")
        grid.add_row(
            name, *([""] if indent else []), text, Text(stamp, style=INK_DIM, no_wrap=True),
        )
        return grid

    def add(self, line: str | Text, dim: bool = False) -> None:
        """Appends `line`, which may span several terminal lines, to the pane and `printed`.

        A string draws in its speaker's colour, dim for a `dim` line; a `Text` keeps the styles
        it carries.
        """
        self._entries.append(("line", line, dim))
        text = _clean_text(line) if isinstance(line, Text) else Text(
            clean(line), style=INK_DIM if dim else _style(line)
        )
        self.printed.append(text.plain)
        self._write_measured(text, text)

    def relabel(self, turn_ids: list[str], display: str) -> None:
        """Shows `display` as the speaker of every entry holding a turn in `turn_ids`."""
        self._replay(lambda label, ids: display if set(ids) & set(turn_ids) else label)

    def _replay(self, relabeled: Callable[[str, list[str]], str]) -> None:
        entries = self._entries
        self._entries = []
        self.printed.clear()

        def draw() -> None:
            for entry in entries:
                if entry[0] == "line":
                    self.add(entry[1], entry[2])
                elif entry[0] == "tool":
                    self._entries.append(entry)
                    self._show_tool(entry)
                elif entry[0] == "provisional":
                    self._entries.append(entry)
                    self._show_turn(entry[2], _provisional_text(entry))
                elif entry[0] == "reply":
                    self._entries.append(entry)
                    self._show_turn(entry[2], Text(clean(entry[3]), style=INK), entry[4])
                else:
                    _, label, words, turn_ids, t_end, stamp = entry
                    label = relabeled(label, turn_ids)
                    self._entries.append(("turn", label, words, turn_ids, t_end, stamp))
                    self._show_turn(label, words, stamp)

        self.redraw(draw)

    def add_provisional(self, utterance_id: str, label: str, words: str) -> None:
        """Shows `words` dim under `label` as the provisional turn of `utterance_id`.

        A later call for the same utterance replaces its words in place and draws them dim again.
        """
        entry = ("provisional", utterance_id, label, words, False)
        index = self._provisional_index(utterance_id)
        if index is None:
            self._entries.append(entry)
            self._show_turn(label, _provisional_text(entry))
            return
        self._entries[index] = entry
        self._replay(lambda shown, _: shown)

    def show_reply(self, utterance_id: str, label: str, words: str) -> None:
        """Shows `words` under `label` as Jarvis's reply in progress for `utterance_id`.

        A later call for the same utterance replaces its words in place.
        """
        index = self._provisional_index(utterance_id)
        if index is None:
            entry = ("reply", utterance_id, label, words, datetime.now().strftime("%H:%M"))
            self._entries.append(entry)
            self._show_turn(label, Text(clean(words), style=INK), entry[4])
        elif self._entries[index][3] != words:
            held = self._entries[index]
            self._entries[index] = (*held[:3], words, held[4])
            self._replay(lambda shown, _: shown)

    def remove_reply(self, utterance_id: str) -> None:
        """Removes the reply in progress of `utterance_id`."""
        kept = [
            entry for entry in self._entries if entry[0] != "reply" or entry[1] != utterance_id
        ]
        if len(kept) != len(self._entries):
            self._entries = kept
            self._replay(lambda shown, _: shown)

    def mark_received(self, utterance_id: str) -> None:
        """Draws the provisional turn of `utterance_id` in full colour, as System 1 received it."""
        index = self._provisional_index(utterance_id)
        if index is None:
            return
        _, _, label, words, _ = self._entries[index]
        self._entries[index] = ("provisional", utterance_id, label, words, True)
        self._replay(lambda shown, _: shown)

    def remove_provisional(self, utterance_id: str | None = None) -> None:
        """Removes the provisional turn of `utterance_id`, or every provisional turn."""
        kept = [
            entry
            for entry in self._entries
            if entry[0] != "provisional" or utterance_id not in (None, entry[1])
        ]
        if len(kept) != len(self._entries):
            self._entries = kept
            self._replay(lambda shown, _: shown)

    def _provisional_index(self, utterance_id: str) -> int | None:
        for index, entry in enumerate(self._entries):
            if entry[0] in ("provisional", "reply") and entry[1] == utterance_id:
                return index
        return None

    def add_turn(
        self,
        label: str,
        words: str | Text | MarkdownWords,
        turn_id: str | None = None,
        span: tuple[float, float] | None = None,
        utterance_id: str | None = None,
        stamp: str | None = None,
    ) -> None:
        """Appends the turn of the speaker `label`; `words` may carry its own styles or be markdown.

        A `turn_id` keeps the turn findable by `relabel`. A `span` of start and end seconds lets
        the turn join the latest entry under the rule of the class. A turn of the utterance
        `utterance_id` takes the place of that utterance's provisional turn. `stamp` is the dim
        time at the right of the turn's first line, the current `HH:MM` when None.
        """
        stamp = datetime.now().strftime("%H:%M") if stamp is None else stamp
        index = None if utterance_id is None else self._provisional_index(utterance_id)
        if index is not None and index < len(self._entries) - 1:
            self._entries[index] = (
                "turn", label, words, [] if turn_id is None else [turn_id],
                None if span is None else span[1], stamp,
            )
            self._replay(lambda shown, _: shown)
            return
        if index is not None:
            self._entries.pop()
            self._replay(lambda shown, _: shown)
        ids = [] if turn_id is None else [turn_id]
        t_end = None if span is None else span[1]
        last = self._entries[-1] if self._entries else None
        if (
            span is not None
            and last is not None
            and last[0] == "turn"
            and last[1] == label
            and last[4] is not None
            and span[0] - last[4] < JOIN_GAP_S
        ):
            joined = Text.assemble(_text(last[2]), " ", _text(words))
            self._entries[-1] = ("turn", label, joined, [*last[3], *ids], t_end, last[5])
            self._replay(lambda shown, _: shown)
            return
        self._entries.append(("turn", label, words, ids, t_end, stamp))
        self._show_turn(label, words, stamp)

    def _show_turn(
        self, label: str, words: str | Text | MarkdownWords, stamp: str = ""
    ) -> None:
        text = _text(words)
        if self._turn_precedes(label):
            self.write(Text(""), width=self._render_width())
        self.printed.append(f"{label}: {text.plain}" if label else text.plain)
        block = TurnBlock(label, self._color(label), text, LABEL_WIDTH, stamp)
        self._write_measured(block, text, LABEL_WIDTH + GAP, STAMP_WIDTH if stamp else 0)

    def _turn_precedes(self, label: str | None = None) -> bool:
        """Tells whether a blank line separates the latest entry from the one before it.

        A turn with a `label` follows the entry above after a blank line; a tool line (no
        `label`) and a continuation turn (empty `label`) sit tight under the entry above.
        """
        return bool(label) and len(self._entries) >= 2

    def on_resize(self) -> None:
        """Redraws every line at the pane's content width, again once the layout has settled."""
        self._rewrap()
        self.call_after_refresh(self._rewrap)

    def _rewrap(self) -> None:
        width = self.scrollable_content_region.width
        if width and (width != self._width or self._rows_stale):
            self._width = width
            self._rows_stale = False
            self._replay(lambda label, _: label)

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


def _provisional_text(entry: tuple[Any, ...]) -> Text:
    """Returns the words of a provisional entry, in full colour once System 1 has received them."""
    return Text(clean(entry[3]), style=INK if entry[4] else INK_DIM)


def _text(words: str | Text | MarkdownWords) -> Text | MarkdownWords:
    if isinstance(words, str):
        return Text(clean(words), style=INK)
    if isinstance(words, Text):
        return _clean_text(words)
    return words


def _clean_text(text: Text) -> Text:
    plain = clean(text.plain)
    return text if plain == text.plain else Text(plain, style=text.style)


def _style(line: str) -> str:
    if line.startswith(("You:", "> ")):
        return WARM
    if line.startswith("Jarvis:"):
        return STEEL
    return INK_DIM
