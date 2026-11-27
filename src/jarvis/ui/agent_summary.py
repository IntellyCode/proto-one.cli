import re

from jarvis.contracts import AgentEntry, AgentRecord

SENTENCES = 2
ARGUMENT_LIMIT = 60
BOUNDARY = re.compile(r"(?<=[.!?])\s+")


def first_sentence(text: str) -> str:
    """Returns the first sentence of `text` on one line."""
    return BOUNDARY.split(" ".join(text.split()), maxsplit=1)[0]


def last_sentences(text: str, count: int = SENTENCES) -> str:
    """Returns the last `count` sentences of `text` on one line."""
    return " ".join(BOUNDARY.split(" ".join(text.split()))[-count:])


class AgentSummaries:
    """What each agent does now, read from its output without a model call.

    `note` takes an `AgentEntry`: a text entry sets the summary to its last two sentences and a
    tool call sets it to the tool's name and first argument (`safari read page https://...`).
    `of` returns the summary of a record: its open question as `asks: ...` while it has one,
    otherwise the latest noted summary, otherwise the tail of its report.
    """

    def __init__(self) -> None:
        self._notes: dict[str, str] = {}

    def note(self, agent_id: str, entry: AgentEntry) -> None:
        """Updates the summary of `agent_id` from `entry`; other entries leave it as it is."""
        if entry.kind == "text" and entry.text.strip():
            self._notes[agent_id] = last_sentences(entry.text)
        elif entry.kind == "tool_call":
            name = (entry.tool or "").replace("_", " ")
            argument = next((str(v) for v in (entry.arguments or {}).values()), "")
            self._notes[agent_id] = f"{name} {argument[:ARGUMENT_LIMIT]}".strip()

    def of(self, record: AgentRecord) -> str:
        """Returns the summary line of `record`."""
        question = next((q for q in record.questions if q.answer is None), None)
        if question is not None:
            return f"asks: {question.question}"
        if record.agent_id in self._notes:
            return self._notes[record.agent_id]
        return last_sentences(record.report) if record.report else ""
