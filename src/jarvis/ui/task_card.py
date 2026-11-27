import textwrap

from rich.text import Text
from textual.events import Click
from textual.message import Message
from textual.widgets import Static

from jarvis.contracts import AgentRecord
from jarvis.ui.agent_summary import ACTIVITY_LINES, AgentSummaries
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, WARM
from jarvis.ui.task_row import DOTS, clock

GOAL_LINES = 3
CARD_HEIGHT = 2 + 1 + GOAL_LINES + ACTIVITY_LINES


class TaskCard(Static):
    """One live agent of the Tasks page: a bordered box of `CARD_HEIGHT` rows.

    The first line holds the status dot, `Core N`, the short name, the status and the time
    (counting up while the agent runs). The goal, the task's text, wraps over up to
    `GOAL_LINES` lines with an ellipsis after the last. The `ACTIVITY_LINES` lines under it hold
    the agent's latest activity from `AgentSummaries`, the newest in full ink, and its open
    question in bold. The whole card is the control: a click posts `Clicked` (`double` set on the
    second click of a double-click), the border lights
    on hover and turns brass while the card is selected (the `-selected` class).
    """

    DEFAULT_CSS = f"""
    TaskCard {{
        height: {CARD_HEIGHT}; padding: 0 1; background: {BG};
        border: round {INK_FAINT};
    }}
    TaskCard:hover {{ border: round {INK_DIM}; }}
    TaskCard.-selected {{ border: round {BRASS}; }}
    """

    class Clicked(Message):
        """The owner clicked the card of `agent_id`; `double` is set on a double-click."""

        def __init__(self, agent_id: str, double: bool) -> None:
            super().__init__()
            self.agent_id = agent_id
            self.double = double

    def __init__(self, agent_id: str) -> None:
        super().__init__()
        self.agent_id = agent_id
        self._record: AgentRecord | None = None
        self._summaries = AgentSummaries()
        self._now = 0.0
        self._shown: tuple | None = None

    def show(self, record: AgentRecord, summaries: AgentSummaries, now: float) -> None:
        """Takes the latest `record`, `summaries` and `now` and draws when the text changed."""
        self._record, self._summaries, self._now = record, summaries, now
        self.redraw()

    def redraw(self, force: bool = False) -> None:
        """Draws the card; an unchanged card stays as it is unless `force` is set."""
        record = self._record
        elapsed = clock((record.ended_ts or self._now) - record.started_ts)
        activity = self._summaries.activity(record)
        key = (record.core, record.name, record.status, record.task, elapsed, tuple(activity))
        if key == self._shown and not force:
            return
        self._shown = key
        width = max((self.size.width or 40) - 4, 8)
        color = DOTS[record.status]
        selected = self.has_class("-selected")
        head = Text(no_wrap=True, overflow="ellipsis")
        head.append("● ", style=color)
        head.append(record.label, style=f"bold {WARM if selected else INK}")
        head.append(f"  {record.name}  ", style=INK)
        head.append(record.status, style=color)
        head.append(f"  {elapsed}", style=INK_DIM)
        task = " ".join(record.task.split())
        goal = textwrap.wrap(task, width, max_lines=GOAL_LINES, placeholder="…")
        out = [head, *(Text(line, style=INK_DIM) for line in goal)]
        out += [Text("")] * (1 + GOAL_LINES - len(out))
        for index, line in enumerate(activity):
            asking = line.startswith("asks:")
            newest = index == len(activity) - 1
            style = f"bold {WARM}" if asking else (INK if newest else INK_DIM)
            clipped = textwrap.shorten(line, width, placeholder="…")
            out.append(Text(clipped, style=style))
        self.update(Text("\n").join(out))

    def on_resize(self) -> None:
        """Draws the card again at the new width."""
        if self._record is not None:
            self.redraw(force=True)

    def on_click(self, event: Click) -> None:
        """Posts `Clicked` for the card."""
        event.stop()
        self.post_message(self.Clicked(self.agent_id, event.chain > 1))
