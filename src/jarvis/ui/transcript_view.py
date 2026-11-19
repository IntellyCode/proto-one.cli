from collections.abc import Callable
from typing import Any

from rich.table import Table
from rich.text import Text
from textual.widgets import RichLog

from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, STEEL, WARM

LABEL_WIDTH = 10
JARVIS = "Jarvis"
PEOPLE = (WARM, BRASS, "#a8b58a", "#b88a8a", "#9a8ab8", "#8ab8aa")


class TranscriptView(RichLog):
    """The transcript pane: the lines of the session, in order, kept for the whole session.

    A turn is a speaker label in a column of `LABEL_WIDTH` cells and the words beside it; a
    line that wraps continues under the words. Jarvis's label draws steel and each person's label
    in the next colour of `PEOPLE`, in order of first appearance. `relabel` redraws the pane with
    a new speaker label on the turns it names. Other lines draw dim. The pane
    follows the tail while scrolled to the bottom and holds its position while scrolled up. Every
    line renders at the pane's content width, the last width seen while the pane is hidden.
    """

    DEFAULT_CSS = f"""
    TranscriptView {{ width: 1fr; background: {BG}; color: {INK}; scrollbar-size: 1 1; }}
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(wrap=True, markup=False, highlight=False, min_width=1, **kwargs)
        self.printed: list[str] = []
        self._colors: dict[str, str] = {JARVIS: STEEL}
        self._width = 0
        self._entries: list[tuple[Any, ...]] = []

    def add(self, line: str | Text, dim: bool = False) -> None:
        """Appends `line`, which may span several terminal lines, to the pane and `printed`.

        A string draws in its speaker's colour, dim for a `dim` line; a `Text` keeps the styles
        it carries.
        """
        self._entries.append(("line", line, dim))
        text = line if isinstance(line, Text) else Text(
            line, style=INK_DIM if dim else _style(line)
        )
        self.printed.append(text.plain)
        self.write(text, width=self._render_width(), scroll_end=self.is_vertical_scroll_end)

    def relabel(self, turn_ids: list[str], display: str) -> None:
        """Shows `display` as the speaker of every turn in `turn_ids` and redraws the pane."""
        self._replay(lambda label, turn_id: display if turn_id in turn_ids else label)

    def _replay(self, relabeled: Callable[[str, str | None], str]) -> None:
        entries = self._entries
        self._entries = []
        self.printed.clear()
        self.clear()
        for entry in entries:
            if entry[0] == "line":
                self.add(entry[1], entry[2])
            else:
                _, label, words, turn_id = entry
                self.add_turn(relabeled(label, turn_id), words, turn_id)

    def add_turn(self, label: str, words: str | Text, turn_id: str | None = None) -> None:
        """Appends the turn of the speaker `label`; `words` may carry its own styles.

        A `turn_id` keeps the turn findable by `relabel`.
        """
        self._entries.append(("turn", label, words, turn_id))
        text = words if isinstance(words, Text) else Text(words, style=INK)
        grid = Table.grid(expand=True, padding=(0, 2, 0, 0))
        grid.add_column(width=LABEL_WIDTH, overflow="fold")
        grid.add_column(ratio=1, overflow="fold")
        grid.add_row(Text(label, style=f"bold {self._color(label)}"), text)
        self.printed.append(f"{label}: {text.plain}")
        self.write(
            grid, width=self._render_width(), expand=True, scroll_end=self.is_vertical_scroll_end
        )

    def on_resize(self) -> None:
        """Redraws every line at the pane's content width when that width changes."""
        width = self.scrollable_content_region.width
        if width and width != self._width:
            self._width = width
            self._replay(lambda label, turn_id: label)

    def _render_width(self) -> int | None:
        """Returns the pane's content width, the last one seen while the pane is hidden."""
        self._width = self.scrollable_content_region.width or self._width
        return self._width or None

    def _color(self, label: str) -> str:
        if label not in self._colors:
            self._colors[label] = PEOPLE[(len(self._colors) - 1) % len(PEOPLE)]
        return self._colors[label]


def _style(line: str) -> str:
    if line.startswith(("You:", "> ")):
        return WARM
    if line.startswith("Jarvis:"):
        return STEEL
    return INK_DIM
