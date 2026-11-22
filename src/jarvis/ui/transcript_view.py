from collections.abc import Callable
from typing import Any

from rich.table import Table
from rich.text import Text

from jarvis.ui.following_log import FollowingLog
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, STEEL, WARM

LABEL_WIDTH = 10
JARVIS = "Jarvis"
JOIN_GAP_S = 5.0
PEOPLE = (WARM, BRASS, "#a8b58a", "#b88a8a", "#9a8ab8", "#8ab8aa")


class TranscriptView(FollowingLog):
    """The transcript pane: the lines of the session, in order, kept for the whole session.

    A turn is a speaker label in a column of `LABEL_WIDTH` cells and the words beside it; a
    line that wraps continues under the words. A voice turn with a time span extends the latest
    entry when that entry is a turn of the same speaker label that ended less than `JOIN_GAP_S`
    seconds before the new turn starts; the entry then shows the words joined with a space.
    A provisional turn, the words System 1 has started a reply on, draws dim under its label and
    gives way in place to the recorded turn of the same utterance or leaves on a withdrawal.
    Jarvis's label draws steel and each person's label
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
        self.write(text, width=self._render_width())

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
                elif entry[0] == "provisional":
                    self._entries.append(entry)
                    self._show_turn(entry[2], Text(entry[3], style=INK_DIM))
                else:
                    _, label, words, turn_ids, t_end = entry
                    label = relabeled(label, turn_ids)
                    self._entries.append(("turn", label, words, turn_ids, t_end))
                    self._show_turn(label, words)

        self.redraw(draw)

    def add_provisional(self, utterance_id: str, label: str, words: str) -> None:
        """Shows `words` dim under `label` as the provisional turn of `utterance_id`.

        A later call for the same utterance replaces its words in place.
        """
        entry = ("provisional", utterance_id, label, words)
        index = self._provisional_index(utterance_id)
        if index is None:
            self._entries.append(entry)
            self._show_turn(label, Text(words, style=INK_DIM))
            return
        self._entries[index] = entry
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
            if entry[0] == "provisional" and entry[1] == utterance_id:
                return index
        return None

    def add_turn(
        self,
        label: str,
        words: str | Text,
        turn_id: str | None = None,
        span: tuple[float, float] | None = None,
        utterance_id: str | None = None,
    ) -> None:
        """Appends the turn of the speaker `label`; `words` may carry its own styles.

        A `turn_id` keeps the turn findable by `relabel`. A `span` of start and end seconds lets
        the turn join the latest entry under the rule of the class. A turn of the utterance
        `utterance_id` takes the place of that utterance's provisional turn.
        """
        index = None if utterance_id is None else self._provisional_index(utterance_id)
        if index is not None and index < len(self._entries) - 1:
            self._entries[index] = (
                "turn", label, words, [] if turn_id is None else [turn_id],
                None if span is None else span[1],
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
            self._entries[-1] = ("turn", label, joined, [*last[3], *ids], t_end)
            self._replay(lambda shown, _: shown)
            return
        self._entries.append(("turn", label, words, ids, t_end))
        self._show_turn(label, words)

    def _show_turn(self, label: str, words: str | Text) -> None:
        text = _text(words)
        grid = Table.grid(expand=True, padding=(0, 2, 0, 0))
        grid.add_column(width=LABEL_WIDTH, overflow="fold")
        grid.add_column(ratio=1, overflow="fold")
        grid.add_row(Text(label, style=f"bold {self._color(label)}"), text)
        self.printed.append(f"{label}: {text.plain}")
        self.write(grid, width=self._render_width(), expand=True)

    def on_resize(self) -> None:
        """Redraws every line at the pane's content width when that width changes."""
        width = self.scrollable_content_region.width
        if width and width != self._width:
            self._width = width
            self._replay(lambda label, _: label)

    def _render_width(self) -> int | None:
        """Returns the pane's content width, the last one seen while the pane is hidden."""
        self._width = self.scrollable_content_region.width or self._width
        return self._width or None

    def _color(self, label: str) -> str:
        if label not in self._colors:
            self._colors[label] = PEOPLE[(len(self._colors) - 1) % len(PEOPLE)]
        return self._colors[label]


def _text(words: str | Text) -> Text:
    return words if isinstance(words, Text) else Text(words, style=INK)


def _style(line: str) -> str:
    if line.startswith(("You:", "> ")):
        return WARM
    if line.startswith("Jarvis:"):
        return STEEL
    return INK_DIM
