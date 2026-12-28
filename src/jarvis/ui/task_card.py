import textwrap

from rich.text import Text
from textual.events import Click, MouseScrollDown, MouseScrollUp
from textual.message import Message
from textual.widgets import Static

from jarvis.contracts import AgentRecord
from jarvis.ui.agent_summary import AgentSummaries, wrap_words
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, WARM
from jarvis.ui.status_marks import asking, mark
from jarvis.ui.task_row import clock

CARD_LINES = 4
EXPANDED_LINES = 2 * CARD_LINES + 2
STYLES = {
    "question": f"bold {BRASS}",
    "thought": INK_DIM,
    "body": INK_DIM,
    "result": INK,
    "action": INK,
    "tool": INK,
}


class TaskCard(Static):
    """One live agent of the Tasks page: a rounded frame one slot tall.

    The top edge carries the identity, `Core N · title`, on the left and the status on the right
    (`● running 1m12s`, `◐ asks 40s`, `✓ done`), joined by the frame's line, the running mark
    pulsing in brass. The inside holds the latest thought or, once done, the first sentences of
    the result (an open question draws in brass), then the current action (`▸ Tool  object`).
    Every card is one slot tall, `CARD_LINES` content lines whatever its content. Ctrl-O toggles
    `expanded`: the card becomes two slots tall (`EXPANDED_LINES` content lines) and shows the
    last steps and then the whole thought or result; text beyond that height scrolls inside the
    card (`scroll_by`, the mouse wheel) under a dim `↓ more` marker.
    The whole card is the control: a click posts `Clicked`, the frame brightens on hover, turns
    brass while the agent asks (`-asking`) and bright ink while the card is selected
    (`-selected`).
    """

    DEFAULT_CSS = f"""
    TaskCard {{
        height: auto; padding: 0 1; background: {BG};
        border: round {INK_FAINT}; border-title-color: {INK}; border-title-style: bold;
        border-title-align: left;
    }}
    TaskCard:hover {{ border: round {INK_DIM}; }}
    TaskCard.-asking {{ border: round {BRASS}; }}
    TaskCard.-selected {{ border: round {WARM}; border-title-color: {WARM}; }}
    """

    class Clicked(Message):
        """The owner clicked the card of `agent_id`; `chain` is 2 for a double-click."""

        def __init__(self, agent_id: str, chain: int) -> None:
            super().__init__()
            self.agent_id = agent_id
            self.chain = chain

    def __init__(self, agent_id: str) -> None:
        super().__init__()
        self.agent_id = agent_id
        self.expanded = False
        self._record: AgentRecord | None = None
        self._summaries = AgentSummaries()
        self._now = 0.0
        self._shown: tuple | None = None
        self.scroll = 0
        self._more = 0

    def show(self, record: AgentRecord, summaries: AgentSummaries, now: float) -> None:
        """Takes the latest `record`, `summaries` and `now` and draws when the text changed."""
        self._record, self._summaries, self._now = record, summaries, now
        self.redraw()

    def redraw(self, force: bool = False) -> None:
        """Draws the card; an unchanged card stays as it is unless `force` is set."""
        record = self._record
        glyph, word, color = mark(record, self._now)
        elapsed = clock((record.ended_ts or self._now) - record.started_ts)
        timer = f" {elapsed}" if record.live else ""
        width = max((self.size.width or 50) - 4, 8)
        lines = (
            self._expanded_lines(record, width)
            if self.expanded
            else self._summaries.glance(record, width)
        )
        room = EXPANDED_LINES if self.expanded else CARD_LINES
        self.scroll = min(self.scroll, max(len(lines) - room, 0)) if self.expanded else 0
        self.set_class(asking(record), "-asking")
        key = (
            record.core,
            record.heading,
            color,
            word,
            timer,
            tuple(lines),
            self.expanded,
            self.has_class("-selected"),
            width,
            self.scroll,
            room,
        )
        if key == self._shown and not force:
            return
        self._shown = key
        left = Text(f" {record.label} · {record.heading} ", style=f"bold {INK}")
        right = Text.assemble(" ", (glyph, color), (f" {word}", color), (timer, INK_DIM), " ")
        edge = WARM if self.has_class("-selected") else (BRASS if asking(record) else INK_FAINT)
        fill = max((self.size.width or 50) - 3 - left.cell_len - right.cell_len, 1)
        self.border_title = Text.assemble(left, ("─" * fill, edge), right)
        self.styles.height = room + 2
        self.update(Text("\n").join(self._window(lines, width, room)))

    def can_scroll(self, direction: int) -> bool:
        """Tells whether the expanded card holds more lines below (`direction` 1) or above (-1)."""
        if not self.expanded:
            return False
        return self.scroll > 0 if direction < 0 else self.scroll < self._more

    def scroll_by(self, direction: int) -> None:
        """Moves the window of the expanded card one line down (`direction` 1) or up (-1)."""
        if self.can_scroll(direction):
            self.scroll += direction
            self.redraw(force=True)

    def _expanded_lines(self, record: AgentRecord, width: int) -> list[tuple[str, str]]:
        """Returns every line of the expanded card: the last steps, then the whole text."""
        out: list[tuple[str, str]] = []
        for kind, text in self._summaries.steps(record):
            wrapped = (
                textwrap.wrap(text, width - 2)
                if kind == "tool"
                else wrap_words(text, width - 2, 1000)
            )
            for index, part in enumerate(wrapped):
                lead = ("▸ " if kind == "tool" else "· ") if index == 0 else "  "
                out.append((kind, lead + part))
        question = next((q.question for q in record.questions if q.answer is None), None)
        if question is not None:
            out += [("question", line) for line in wrap_words(question, width, 1000)]
        full = (
            self._summaries.full_thought(record)
            if record.live
            else self._summaries.full_result(record)
        )
        for paragraph in full.split("\n\n"):
            out += [
                ("body" if record.live else "result", line)
                for line in wrap_words(paragraph, width, 1000)
            ] + [("body", "")]
        return out[:-1] if out and out[-1] == ("body", "") else out

    def _window(self, lines: list[tuple[str, str]], width: int, room: int) -> list[Text]:
        shown = lines[self.scroll : self.scroll + room] if self.expanded else lines[:room]
        self._more = max(len(lines) - room, 0)
        out = [Text(text, style=STYLES[kind]) for kind, text in shown]
        out += [Text("")] * (room - len(out))
        if self.expanded and self.scroll < self._more:
            out[-1] = Text("↓ more".rjust(width), style=INK_DIM)
        return out

    def on_resize(self) -> None:
        """Draws the card again at the new width."""
        if self._record is not None:
            self.redraw(force=True)

    def on_mouse_scroll_down(self, event: MouseScrollDown) -> None:
        """Scrolls an expanded card down."""
        if self.can_scroll(1):
            event.stop()
            self.scroll_by(1)

    def on_mouse_scroll_up(self, event: MouseScrollUp) -> None:
        """Scrolls an expanded card up."""
        if self.can_scroll(-1):
            event.stop()
            self.scroll_by(-1)

    def on_click(self, event: Click) -> None:
        """Posts `Clicked` for the card."""
        event.stop()
        self.post_message(self.Clicked(self.agent_id, event.chain))
