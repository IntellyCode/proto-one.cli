import textwrap
from typing import Any

from rich.text import Text
from textual.binding import Binding
from textual.events import Click, MouseScrollDown, MouseScrollUp
from textual.message import Message
from textual.widget import Widget

from jarvis.contracts import AgentRecord, AgentStatus
from jarvis.ui.agent_summary import AgentSummaries, first_sentence
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM

FAILED = "#b85c4a"
DOTS: dict[AgentStatus, str] = {
    "starting": BRASS,
    "running": BRASS,
    "idle": STEEL,
    "stopped": INK_DIM,
    "failed": FAILED,
}
CARD_HEIGHT = 6
COLUMN_GAP = 2
TWO_COLUMNS_FROM = 100
NAME_WIDTH = 24
STATUS_WIDTH = 9


def columns_for(width: int) -> int:
    """Returns the number of card columns for a pane `width` cells wide: two from 100 cells."""
    return 2 if width >= TWO_COLUMNS_FROM else 1


class TaskCards(Widget, can_focus=True):
    """The agent cards of the Tasks view, with the recent agents in a list under them.

    `show` takes the records, the `AgentSummaries` and the wall-clock time. An agent with a core
    has a card, in core order, in a grid of `columns_for(width)` columns; a card is a box of
    `CARD_HEIGHT` rows holding the status dot (brass starting or running, steel idle, dim
    stopped, red failed), `Core N`, the short name, the status and the time on its first line,
    the first sentence of the task on its second and the summary of what the agent does now over
    the last two. A recent agent, one without a core, has a compact row under the heading
    `Recent`, which follows directly under the cards: its name, status and the time since it
    finished, newest first. The cards and the rows scroll together to keep the selection in view.
    Arrow keys move the selection over the cards and then the recent rows, a click selects, Enter
    posts `Operated` with `open`, `i` with `interrupt`, `s` with `stop`, `r` with `resume` and
    Delete or Backspace with `delete`; every selection change posts `Selected`.
    """

    DEFAULT_CSS = f"""
    TaskCards {{ height: 1fr; background: {BG}; }}
    """
    BINDINGS = [
        Binding("up", "select(0, -1)", show=False),
        Binding("down", "select(0, 1)", show=False),
        Binding("left", "select(-1, 0)", show=False),
        Binding("right", "select(1, 0)", show=False),
        Binding("enter", "operate('open')", show=False),
        Binding("i", "operate('interrupt')", show=False),
        Binding("s", "operate('stop')", show=False),
        Binding("r", "operate('resume')", show=False),
        Binding("delete,backspace", "operate('delete')", show=False),
    ]
    KEYS = ("up", "down", "left", "right", "enter", "i", "s", "r", "delete", "backspace")

    class Selected(Message):
        """The selection moved to another agent."""

    class Operated(Message):
        """The owner asked for `operation` on the agent `agent_id`."""

        def __init__(self, operation: str, agent_id: str) -> None:
            super().__init__()
            self.operation = operation
            self.agent_id = agent_id

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.cards: list[AgentRecord] = []
        self.recent: list[AgentRecord] = []
        self._summaries = AgentSummaries()
        self._selected_id: str | None = None
        self._top = 0
        self._now = 0.0

    @property
    def columns(self) -> int:
        """The number of card columns at the widget's width."""
        return columns_for(self.content_size.width)

    @property
    def selected_id(self) -> str | None:
        """The id of the selected agent, None while there are no agents."""
        return self._selected_id

    @property
    def _grid_lines(self) -> int:
        return self._grid_rows() * CARD_HEIGHT

    def show(self, records: list[AgentRecord], summaries: AgentSummaries, now: float) -> None:
        """Draws `records` for the wall-clock time `now`."""
        self.cards = sorted((r for r in records if r.core is not None), key=lambda r: r.core or 0)
        self.recent = sorted(
            (r for r in records if r.core is None),
            key=lambda r: r.ended_ts or r.started_ts,
            reverse=True,
        )
        self._summaries = summaries
        self._now = now
        items = self.cards + self.recent
        if self._selected_id not in {r.agent_id for r in items}:
            self._selected_id = items[0].agent_id if items else None
        self._scroll()
        self.refresh()

    def render(self) -> Text:
        """Returns the visible lines of the cards with the recent rows directly under them."""
        if not self.cards and not self.recent:
            return Text("No agents yet.", style=INK_DIM)
        lines = self._card_lines()
        if self.recent:
            lines += self._recent_lines()
        return Text("\n").join(lines[self._top : self._top + self.content_size.height])

    def _card_lines(self) -> list[Text]:
        columns = self.columns
        width = (self.content_size.width - COLUMN_GAP * (columns - 1)) // columns
        lines: list[Text] = []
        for row in range(self._grid_rows()):
            cards = [
                self._card(record, width)
                for record in self.cards[row * columns : (row + 1) * columns]
            ]
            for index in range(CARD_HEIGHT):
                line = Text(no_wrap=True)
                for position, card in enumerate(cards):
                    line.append(" " * COLUMN_GAP * (position > 0))
                    line.append_text(card[index])
                lines.append(line)
        return lines

    def _card(self, record: AgentRecord, width: int) -> list[Text]:
        chosen = record.agent_id == self._selected_id
        border = WARM if chosen else INK_FAINT
        inner = max(width - 4, 1)
        color = DOTS[record.status]
        head = Text(no_wrap=True)
        head.append("● ", style=color)
        head.append(record.label, style=f"bold {WARM if chosen else INK}")
        head.append(f"  {record.name}  ", style=INK)
        head.append(record.status, style=color)
        elapsed = _clock((record.ended_ts or self._now) - record.started_ts)
        head.append(f"  {elapsed}", style=INK_DIM)
        summary = self._summaries.of(record)
        style = f"bold {WARM}" if summary.startswith("asks:") else INK
        wrapped = textwrap.wrap(summary, inner, max_lines=2, placeholder="…")
        body = [
            head,
            Text(first_sentence(record.task), style=INK_DIM),
            *(Text(line, style=style) for line in wrapped),
        ]
        body += [Text("")] * (CARD_HEIGHT - 2 - len(body))
        top = Text("╭" + "─" * (width - 2) + "╮", style=border)
        bottom = Text("╰" + "─" * (width - 2) + "╯", style=border)
        rows = [
            Text.assemble(("│ ", border), _fit(line, inner), (" │", border)) for line in body
        ]
        return [top, *rows, bottom]

    def _recent_lines(self) -> list[Text]:
        lines = [Text(f"Recent · {len(self.recent)}", style=f"bold {INK_DIM}")]
        for record in self.recent:
            chosen = record.agent_id == self._selected_id
            line = Text(no_wrap=True, overflow="ellipsis")
            line.append("▸ " if chosen else "  ", style=BRASS)
            line.append(f"{record.name:<{NAME_WIDTH}}", style=f"bold {WARM}" if chosen else INK)
            line.append(f"{record.status:<{STATUS_WIDTH}}", style=DOTS[record.status])
            ago = _clock(self._now - (record.ended_ts or self._now))
            line.append(f"finished {ago} ago", style=INK_DIM)
            lines.append(line)
        return lines

    def _grid_rows(self) -> int:
        return -(-len(self.cards) // self.columns)

    def _scroll(self) -> None:
        ids = [r.agent_id for r in self.cards + self.recent]
        index = ids.index(self._selected_id) if self._selected_id in ids else 0
        if index < len(self.cards):
            first = index // self.columns * CARD_HEIGHT
            last = first + CARD_HEIGHT - 1
        else:
            first = last = self._grid_lines + 1 + index - len(self.cards)
        height = max(self.content_size.height, 1)
        self._top = min(max(self._top, last - height + 1), first)
        self._top = max(min(self._top, self._total_lines() - height), 0)

    def _total_lines(self) -> int:
        return self._grid_lines + (1 + len(self.recent) if self.recent else 0)

    def on_click(self, event: Click) -> None:
        """Selects the card or the recent row under the click."""
        line = self._top + event.y
        if line < self._grid_lines:
            columns = self.columns
            width = (self.content_size.width - COLUMN_GAP * (columns - 1)) // columns
            column = min(event.x // (width + COLUMN_GAP), columns - 1)
            index = line // CARD_HEIGHT * columns + column
            if index < len(self.cards):
                self._select(self.cards[index].agent_id)
        else:
            index = line - self._grid_lines - 1
            if 0 <= index < len(self.recent):
                self._select(self.recent[index].agent_id)

    def on_mouse_scroll_down(self, event: MouseScrollDown) -> None:
        """Scrolls the card rows down."""
        self._top = min(self._top + 1, max(self._total_lines() - self.content_size.height, 0))
        self.refresh()
        event.stop()

    def on_mouse_scroll_up(self, event: MouseScrollUp) -> None:
        """Scrolls the card rows up."""
        self._top = max(self._top - 1, 0)
        self.refresh()
        event.stop()

    def action_select(self, dx: int, dy: int) -> None:
        """Moves the selection one card across (`dx`) or one row down (`dy`).

        Down from the last card row enters the recent rows and up from the first recent row
        returns to the last card.
        """
        items = self.cards + self.recent
        if not items:
            return
        ids = [r.agent_id for r in items]
        index = ids.index(self._selected_id) if self._selected_id in ids else 0
        cards, columns = len(self.cards), self.columns
        if index < cards:
            target = index + dx + dy * columns
            if dy > 0 and target >= cards:
                target = cards if self.recent else index
            if dx and not 0 <= index % columns + dx < columns:
                target = index
        else:
            target = index + dy
            if target < cards:
                target = cards - 1 if cards else index
            if dx:
                target = index
        if 0 <= target < len(items) and target != index:
            self._select(items[target].agent_id)

    def action_operate(self, operation: str) -> None:
        """Posts `Operated` for the selected agent."""
        if self._selected_id is not None:
            self.post_message(self.Operated(operation, self._selected_id))

    def _select(self, agent_id: str) -> None:
        self._selected_id = agent_id
        self._scroll()
        self.refresh()
        self.post_message(self.Selected())


def _fit(text: Text, width: int) -> Text:
    text = text.copy()
    text.truncate(width, overflow="ellipsis", pad=True)
    return text


def _clock(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"
