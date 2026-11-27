from datetime import datetime

from rich.text import Text
from textual.events import Click
from textual.message import Message
from textual.widgets import Static

from jarvis.contracts import AgentRecord
from jarvis.ui.agent_summary import AgentSummaries, wrap_words
from jarvis.ui.palette import BAND, BAND_HI, BG, BRASS, FAILED, INK, INK_DIM, WARM
from jarvis.ui.status_marks import humanize, mark

UNLAID_WIDTH = 80
WAITING = "waiting for a core"
GIST_LINES = 1
HOVER = BAND
SELECTED = BAND_HI


def clock(seconds: float) -> str:
    """Returns `seconds` as `42s`, `3m05s` or `1h02m`."""
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def finish_time(ts: float, now: float) -> str:
    """Returns the finish time of `ts` as `HH:MM` on the day of `now`, else weekday and time."""
    moment = datetime.fromtimestamp(ts)
    same_day = moment.date() == datetime.fromtimestamp(now).date()
    return moment.strftime("%H:%M" if same_day else "%a %H:%M")


class TaskRow(Static):
    """One recent agent of the Tasks page, an item of the history list.

    Line 1 holds the status mark (`✓` or `✕`), the title in bold ink and the finish time dim at
    the right edge. Line 2 holds the gist of the result, its first sentence with the markdown
    rendered, dim and indented under the title; a blank line pads the item. Ctrl-O toggles
    `expanded`, which shows the whole result in place of the gist. The whole
    item is the click target (while the agent's message waits for a core the gist reads
    `waiting for a core`): a click posts `Clicked`, hover paints a faint band and the
    `-selected` class a brass bar at the left edge and the brighter band.
    """

    DEFAULT_CSS = f"""
    TaskRow {{
        height: auto; padding: 0 1 1 1; background: {BG}; border-left: outer {BG};
    }}
    TaskRow:hover {{ background: {HOVER}; }}
    TaskRow.-selected {{ background: {SELECTED}; border-left: outer {BRASS}; }}
    """

    class Clicked(Message):
        """The owner clicked the item of `agent_id`; `chain` is 2 for a double-click."""

        def __init__(self, agent_id: str, chain: int) -> None:
            super().__init__()
            self.agent_id = agent_id
            self.chain = chain

    def __init__(self, agent_id: str) -> None:
        super().__init__()
        self.agent_id = agent_id
        self.expanded = False
        self._shown: tuple | None = None
        self._record: AgentRecord | None = None
        self._summaries = AgentSummaries()
        self._now = 0.0

    def show(self, record: AgentRecord, summaries: AgentSummaries, now: float) -> None:
        """Takes the latest `record`, `summaries` and `now` and draws when the text changed."""
        self._record, self._summaries, self._now = record, summaries, now
        self.redraw()

    def redraw(self, force: bool = False) -> None:
        """Draws the item; an unchanged item stays as it is unless `force` is set."""
        record = self._record
        selected = self.has_class("-selected")
        when = finish_time(record.ended_ts or record.started_ts, self._now)
        if record.waiting:
            body = WAITING
        elif self.expanded:
            body = self._summaries.full_result(record)
        else:
            body = self._summaries.result(record)
        key = (record.name, record.status, when, body, selected, self.expanded, self.size.width)
        if key == self._shown and not force:
            return
        self._shown = key
        width = max((self.size.width or UNLAID_WIDTH) - 4, 8)
        glyph, _, color = mark(record, self._now)
        color = FAILED if record.status == "failed" else color
        title = humanize(record.name)
        head = Text(no_wrap=True)
        head.append(f"{glyph} ", style=color)
        head.append(title, style=f"bold {WARM if selected else INK}")
        head.append(" " * max(width + 2 - head.cell_len - len(when), 2))
        head.append(when, style=INK_DIM)
        gist = self._wrapped(body, width - 2)
        out = [head, *(Text("  " + line, style=INK_DIM) for line in gist)]
        self.update(Text("\n").join(out))

    def _wrapped(self, body: str, width: int) -> list[str]:
        if not self.expanded:
            return wrap_words(body, width, GIST_LINES)
        lines: list[str] = []
        for paragraph in body.split("\n\n"):
            lines += [*wrap_words(paragraph, width, 1000), ""]
        return lines[:-1]

    def on_resize(self) -> None:
        """Draws the item again at the new width."""
        if self._record is not None:
            self.redraw(force=True)

    def on_click(self, event: Click) -> None:
        """Posts `Clicked` for the item."""
        event.stop()
        self.post_message(self.Clicked(self.agent_id, event.chain))
