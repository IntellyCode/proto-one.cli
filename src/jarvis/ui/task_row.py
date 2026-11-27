import textwrap

from rich.text import Text
from textual.events import Click
from textual.message import Message
from textual.widgets import Static

from jarvis.contracts import AgentRecord, AgentStatus
from jarvis.ui.agent_summary import AgentSummaries, first_sentences
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, STEEL, WARM

FAILED = "#b85c4a"
DOTS: dict[AgentStatus, str] = {
    "starting": BRASS,
    "running": BRASS,
    "idle": STEEL,
    "stopped": INK_DIM,
    "failed": FAILED,
}
CORE_WIDTH = 14
META_WIDTH = 22
SENTENCE_LINES = 2
UNLAID_WIDTH = 80
WAITING = "waiting for a core"
HOVER = "#181611"
SELECTED = "#211d15"


def clock(seconds: float) -> str:
    """Returns `seconds` as `42s`, `3m05s` or `1h02m`."""
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


class TaskRow(Static):
    """One recent agent of the Tasks page: a name column, a sentence column and a status column.

    The name column holds the status dot and the agent's name. The sentence column holds the
    first sentence of the agent's result or its last activity, on up to two lines; expanded, it
    holds the task's first sentences, the whole sentence and the model. The status column holds
    the status word and the time since the agent finished and ends in `▸`, or `▾` while
    expanded. `show` takes the record, the `AgentSummaries` and the wall-clock time and draws
    when the text changed. A click posts `Clicked` with `fold` set on the status column and
    `double` set on the second click of a double-click. While the agent's message waits for a
    core the sentence column reads `waiting for a core`. The `-selected` class draws the
    brass bar and the raised background.
    """

    DEFAULT_CSS = f"""
    TaskRow {{ height: auto; padding: 0 1 0 0; background: {BG}; }}
    TaskRow:hover {{ background: {HOVER}; }}
    TaskRow.-selected {{ background: {SELECTED}; }}
    """

    class Clicked(Message):
        """The owner clicked the row of `agent_id`; `fold` is set on the status column."""

        def __init__(self, agent_id: str, fold: bool, double: bool) -> None:
            super().__init__()
            self.agent_id = agent_id
            self.fold = fold
            self.double = double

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
        """Draws the row; an unchanged row stays as it is unless `force` is set."""
        record = self._record
        selected = self.has_class("-selected")
        sentence = WAITING if record.waiting else self._summaries.headline(record)
        meta = self._meta(record)
        key = (record.core, record.name, record.model, sentence, meta, selected, self.expanded)
        if key == self._shown and not force:
            return
        self._shown = key
        width = (self.size.width or UNLAID_WIDTH) - 1
        text_width = max(width - CORE_WIDTH - META_WIDTH - 3, 8)
        lines = self._sentence_lines(record, sentence, text_width, selected)
        dot = DOTS[record.status]
        core = Text(no_wrap=True)
        core.append("● ", style=dot)
        core.append(record.label, style=f"bold {WARM if selected else INK}")
        out = Text(no_wrap=True)
        for index, line in enumerate(lines):
            out.append("▌ " if selected else "  ", style=BRASS)
            out.append_text(_fit(core if index == 0 else Text(""), CORE_WIDTH))
            out.append(" ")
            out.append_text(_fit(line, text_width))
            out.append(" ")
            if index == 0:
                out.append_text(self._status(record, meta))
            out.append("\n" if index < len(lines) - 1 else "")
        self.update(out)

    def _sentence_lines(
        self, record: AgentRecord, sentence: str, width: int, selected: bool
    ) -> list[Text]:
        asking = sentence.startswith("asks:") or sentence == WAITING
        style = f"bold {WARM}" if asking else (WARM if selected else INK)
        if not self.expanded:
            wrapped = textwrap.wrap(sentence, width, max_lines=SENTENCE_LINES, placeholder="…")
            return [Text(line, style=style) for line in wrapped or [""]]
        task = textwrap.wrap(first_sentences(record.task), width)
        lines = [Text(line, style=INK_DIM) for line in task]
        lines += [Text(line, style=style) for line in textwrap.wrap(sentence, width)]
        lines.append(Text(record.model, style=INK_DIM))
        return lines

    def _meta(self, record: AgentRecord) -> str:
        return f"{clock(self._now - (record.ended_ts or self._now))} ago"

    def _status(self, record: AgentRecord, time_text: str) -> Text:
        asking = any(q.answer is None for q in record.questions)
        word = "asks" if asking else record.status
        text = Text(no_wrap=True)
        text.append(word, style=f"bold {WARM}" if asking else DOTS[record.status])
        text.append(f" {time_text} ", style=INK_DIM)
        text.append("▾" if self.expanded else "▸", style=INK_DIM)
        pad = META_WIDTH - text.cell_len
        return Text(" " * pad) + text if pad > 0 else _fit(text, META_WIDTH)

    def on_resize(self) -> None:
        """Draws the row again at the new width."""
        if self._record is not None:
            self.redraw(force=True)

    def on_click(self, event: Click) -> None:
        """Posts `Clicked` for the row."""
        event.stop()
        fold = event.x >= self.size.width - META_WIDTH - 2
        self.post_message(self.Clicked(self.agent_id, fold, event.chain > 1))


def _fit(text: Text, width: int) -> Text:
    text = text.copy()
    text.truncate(width, overflow="ellipsis", pad=True)
    return text
