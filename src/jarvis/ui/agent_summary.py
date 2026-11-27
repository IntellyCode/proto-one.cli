import re
from collections import deque

from jarvis.contracts import AgentEntry, AgentRecord

SENTENCES = 2
ACTIVITY_LINES = 3
ARGUMENT_LIMIT = 60
BOUNDARY = re.compile(r"(?<=[.!?])\s+")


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

    def note(self, agent_id: str, entry: AgentEntry) -> None:
        """Updates the summary of `agent_id` from `entry`; other entries leave it as it is."""
        if entry.kind == "text" and entry.text.strip():
            self._line(agent_id, last_sentences(entry.text))
        elif entry.kind == "tool_call":
            name = (entry.tool or "").replace("_", " ")
            argument = next((str(v) for v in (entry.arguments or {}).values()), "")
            self._line(agent_id, f"{name} {argument[:ARGUMENT_LIMIT]}".strip())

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

    def _line(self, agent_id: str, line: str) -> None:
        self._notes.setdefault(agent_id, deque(maxlen=ACTIVITY_LINES)).append(line)
