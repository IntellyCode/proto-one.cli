import re
import textwrap
from collections import deque

from jarvis.contracts import AgentEntry, AgentRecord
from jarvis.ui.latex_text import latex_to_unicode

SENTENCES = 2
ACTIVITY_LINES = 3
STEPS = 6
ARGUMENT_LIMIT = 60
BOUNDARY = re.compile(r"(?<=[.!?])\s+")
MARKERS = re.compile(r"(\*\*|__|`|^#+\s*|^[-*]\s+)", re.MULTILINE)
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def plain_markdown(text: str) -> str:
    """Returns `text` with its markdown markers dropped and its LaTeX formulas as Unicode."""
    return MARKERS.sub("", LINK.sub(r"\1", latex_to_unicode(text)))


def wrap_words(text: str, width: int, lines: int) -> list[str]:
    """Returns `text` wrapped at word boundaries over at most `lines` lines of `width` cells.

    The last allowed line ends in an ellipsis after a whole word when the text continues.
    """
    return textwrap.wrap(" ".join(text.split()), width, max_lines=lines, placeholder="…")


def first_sentence(text: str) -> str:
    """Returns the first sentence of `text` on one line."""
    return BOUNDARY.split(" ".join(text.split()), maxsplit=1)[0]


def first_sentences(text: str, count: int = SENTENCES) -> str:
    """Returns the first `count` sentences of `text` on one line."""
    return " ".join(BOUNDARY.split(" ".join(text.split()))[:count])


def last_sentences(text: str, count: int = SENTENCES) -> str:
    """Returns the last `count` sentences of `text` on one line."""
    return " ".join(BOUNDARY.split(" ".join(text.split()))[-count:])


class AgentSummaries:
    """What each agent does now, read from its output without a model call.

    `note` takes an `AgentEntry`: a text entry adds its last two sentences and a tool call adds
    the tool's name and first argument (`safari read page https://...`) as the agent's latest
    activity; the latest `ACTIVITY_LINES` lines stay.
    `of` returns the summary of a record: its open question as `asks: ...` while it has one,
    otherwise the latest noted summary, otherwise the tail of its report. `activity` returns the
    lines of the agent's latest activity, oldest first, the open question as the last one.
    `headline` returns the line of a task row: the question while one is open, the first sentence
    of the report (the error of a failed agent) once the agent has finished, otherwise `of`.
    """

    def __init__(self) -> None:
        self._notes: dict[str, deque[str]] = {}
        self._tools: dict[str, tuple[str, str]] = {}
        self._thoughts: dict[str, str] = {}
        self._full: dict[str, str] = {}
        self._steps: dict[str, deque[tuple[str, str]]] = {}

    def note(self, agent_id: str, entry: AgentEntry) -> None:
        """Updates the summary of `agent_id` from `entry`; other entries leave it as it is."""
        if entry.kind == "text" and entry.text.strip():
            self._line(agent_id, last_sentences(entry.text))
            self._thoughts[agent_id] = last_sentences(entry.text)
            self._full[agent_id] = entry.text
            self._step(agent_id, "thought", plain_markdown(entry.text))
        elif entry.kind == "tool_call":
            name = (entry.tool or "").replace("_", " ")
            argument = next((str(v) for v in (entry.arguments or {}).values()), "")
            self._line(agent_id, f"{name} {argument[:ARGUMENT_LIMIT]}".strip())
            self._tools[agent_id] = (entry.tool or "", argument)
            self._step(agent_id, "tool", f"{entry.tool}  {argument}".strip())

    def tool(self, record: AgentRecord) -> tuple[str, str] | None:
        """Returns the name and first argument of the latest tool call of `record`."""
        return self._tools.get(record.agent_id)

    def steps(self, record: AgentRecord) -> list[tuple[str, str]]:
        """Returns the last `STEPS` steps of `record` as (`tool`/`thought`, text), oldest first."""
        return list(self._steps.get(record.agent_id, ()))

    def glance(self, record: AgentRecord, width: int) -> list[tuple[str, str]]:
        """Returns the lines of the card view of `record` for `width` cells as (kind, text).

        The kinds are `question` (an open question, up to two lines), `thought` (the latest
        thought of a live agent, up to two lines), `result` (the result of a finished agent, up
        to three lines) and `action` (the current tool of a live agent, up to two lines).
        """
        out: list[tuple[str, str]] = []
        question = next((q.question for q in record.questions if q.answer is None), None)
        if question is not None:
            out += [("question", line) for line in wrap_words(question, width, 2)]
        elif record.live:
            out += [("thought", line) for line in wrap_words(self.thought(record), width, 2)]
        else:
            out += [("result", line) for line in wrap_words(self.thought(record), width, 3)]
        tool = self._tools.get(record.agent_id) if record.live else None
        if tool is not None:
            action = f"▸ {tool[0]}  {tool[1]}".rstrip()
            wrapped = textwrap.wrap(action, width, max_lines=2, placeholder="…")
            out += [("action", line) for line in wrapped]
        return out

    def full_result(self, record: AgentRecord) -> str:
        """Returns the whole result of `record` (the error of a failed agent) as plain text."""
        text = record.error if record.status == "failed" and record.error else record.report
        return plain_markdown(text.strip()) if text else ""

    def full_thought(self, record: AgentRecord) -> str:
        """Returns the whole latest thought of `record` as plain text."""
        return plain_markdown(self._full.get(record.agent_id, ""))

    def thought(self, record: AgentRecord) -> str:
        """Returns the latest thought of `record` as plain text; a finished agent's result leads."""
        if not record.live and (record.report or record.error):
            return plain_markdown(first_sentences(record.report or record.error, 3))
        return plain_markdown(self._thoughts.get(record.agent_id, ""))

    def result(self, record: AgentRecord, count: int = 1) -> str:
        """Returns the first `count` sentences of the result of `record` as plain text."""
        text = record.error if record.status == "failed" and record.error else record.report
        return plain_markdown(first_sentences(text, count)) if text else ""

    def paragraph(self, record: AgentRecord) -> str:
        """Returns the first paragraph of the result of `record` as plain text."""
        text = record.error if record.status == "failed" and record.error else record.report
        return plain_markdown(text.strip().split("\n\n")[0]) if text else ""

    def of(self, record: AgentRecord) -> str:
        """Returns the summary line of `record`."""
        question = next((q for q in record.questions if q.answer is None), None)
        if question is not None:
            return f"asks: {question.question}"
        if record.agent_id in self._notes:
            return self._notes[record.agent_id][-1]
        return last_sentences(record.report) if record.report else ""

    def headline(self, record: AgentRecord) -> str:
        """Returns the one-line account of `record` for its row."""
        if any(q.answer is None for q in record.questions) or record.live:
            return self.of(record)
        if record.status == "failed" and record.error:
            return first_sentence(record.error)
        return first_sentence(record.report) if record.report else self.of(record)

    def activity(self, record: AgentRecord) -> list[str]:
        """Returns the latest activity lines of `record`, oldest first."""
        lines = list(self._notes.get(record.agent_id, ()))
        if not lines and record.report:
            lines = [last_sentences(record.report)]
        question = next((q for q in record.questions if q.answer is None), None)
        if question is not None:
            lines = lines[-(ACTIVITY_LINES - 1) :] + [f"asks: {question.question}"]
        return lines

    def _step(self, agent_id: str, kind: str, text: str) -> None:
        self._steps.setdefault(agent_id, deque(maxlen=STEPS)).append((kind, text))

    def _line(self, agent_id: str, line: str) -> None:
        self._notes.setdefault(agent_id, deque(maxlen=ACTIVITY_LINES)).append(line)
