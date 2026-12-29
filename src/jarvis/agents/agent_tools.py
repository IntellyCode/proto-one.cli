from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentEntry, AgentRecord
from jarvis.tools import Act, Tool
from jarvis.tools.reply import EMPTY_SCHEMA, text

if TYPE_CHECKING:
    from jarvis.agents.agents import Agents

_AGENT = {
    "type": "string",
    "description": "The agent's core (`Core 3` or `3`), its name, its heading (the title "
    "`agent_list` shows), its id, or the first 4 or more characters of its id.",
}
_START_SCHEMA = {
    "type": "object",
    "properties": {
        "task": {
            "type": "string",
            "description": "The brief: the goal, the files involved, and what the agent returns.",
        },
        "title": {
            "type": "string",
            "description": "A few words in the owner's terms on what the agent is for, such as "
            "`Tea prices in Munich`; cards, lists and the transcript show it.",
        },
        "name": {"type": "string", "description": "A short name; empty derives one from the task."},
    },
    "required": ["task", "title"],
}
_READ_SCHEMA = {
    "type": "object",
    "properties": {
        "agent": _AGENT,
        "count": {"type": "integer", "minimum": 1, "description": "How many latest entries."},
    },
    "required": ["agent"],
}
_MESSAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "agent": _AGENT,
        "text": {"type": "string", "description": "The message, with the context it needs."},
    },
    "required": ["agent", "text"],
}
_ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "agent": _AGENT,
        "question_id": {"type": "string", "description": "The id of the agent's question."},
        "answer": {"type": "string"},
    },
    "required": ["agent", "question_id", "answer"],
}
_AGENT_SCHEMA = {"type": "object", "properties": {"agent": _AGENT}, "required": ["agent"]}
READ_COUNT = 5
"""The entries `agent_read` shows by default."""

READ_MAX = 30
"""The most entries one `agent_read` call shows."""

READ_CHARS = 2000
"""The characters of one entry `agent_read` shows."""


class AgentTools:
    """System 1's tools for Jarvis's agents, served by the `jarvis` server.

    `agent_start` opens an agent on a brief, `agent_list` lists the agents, `agent_read` shows an
    agent's status, report, open questions and latest entries, `agent_message` sends a
    message and wakes an agent that is not live, `agent_answer` answers a question of an agent,
    `agent_interrupt` cuts the running query, `agent_stop` closes the process and
    `agent_delete` drops an agent. A refusal of `Agents` raises and answers as an error.
    """

    SUMMARY = (
        "- Agents: your own agents: start, list, read, message, answer, interrupt, stop and delete."
    )

    def __init__(self, agents: "Agents", config: AgentsConfig):
        self._agents = agents
        self._config = config
        self.tools: list[Tool] = [
            Tool(
                "agent_start",
                "Starts an agent: a research helper, a Claude Code session that finds, reads, "
                "runs and reports on one task while the conversation goes on. Returns the "
                "agent's core, id and name.",
                _START_SCHEMA,
                Act.LOOK,
                self._start,
            ),
            Tool(
                "agent_list",
                "Lists the agents with a core as `Core N · heading · status · task` and the recent "
                "ones as `recent · heading · finished <time> ago`.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._list,
                reads=True,
            ),
            Tool(
                "agent_read",
                "Reads one agent: status, report, open questions and its latest entries.",
                _READ_SCHEMA,
                Act.LOOK,
                self._read,
                reads=True,
            ),
            Tool(
                "agent_message",
                "Sends a message to an agent. An idle, finished, stopped, failed or recent agent "
                "wakes with it on a free core.",
                _MESSAGE_SCHEMA,
                Act.LOOK,
                self._message,
            ),
            Tool(
                "agent_answer",
                "Answers a question an agent put through escalate.",
                _ANSWER_SCHEMA,
                Act.LOOK,
                self._answer,
            ),
            Tool(
                "agent_interrupt",
                "Cuts the query an agent runs; the agent turns idle and wakes on a message.",
                _AGENT_SCHEMA,
                Act.LOOK,
                self._interrupt,
            ),
            Tool("agent_stop", "Closes an agent's process.", _AGENT_SCHEMA, Act.LOOK, self._stop),
            Tool(
                "agent_delete",
                "Stops an agent and drops it.",
                _AGENT_SCHEMA,
                Act.LOOK,
                self._delete,
            ),
        ]

    async def _start(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            record = await self._agents.start(args["task"], args.get("name"), args["title"])
            if record.status == "failed":
                return f"{record.label} failed to start: {record.error}"
            return f"{record.label} (id {record.agent_id}) runs: {record.heading}"

        return text(await run())

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        records = self._agents.snapshot()
        if not records:
            return text("No agents.")
        return text("\n".join(_line(record, self._agents.now()) for record in records))

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            agent_id = self._agents.resolve(args["agent"])
            count = min(args.get("count") or READ_COUNT, READ_MAX)
            record = self._agents.record(agent_id)
            entries = (await self._agents.entries(agent_id))[-count:]
            lines = [_line(record, self._agents.now())]
            if record.report:
                lines.append(f"Report: {record.report}")
            lines += [
                f"Question {q.question_id}{' (blocking)' if q.blocking else ''}: {q.question} "
                f"Default: {q.default}"
                for q in record.questions
                if q.answer is None
            ]
            lines += [_entry(entry, READ_CHARS) for entry in entries]
            return "\n".join(lines)

        return text(await run())

    async def _message(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            agent_id = self._agents.resolve(args["agent"])
            await self._agents.message(agent_id, args["text"], "jarvis")
            return "Sent."

        return text(await run())

    async def _answer(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            await self._agents.answer(
                self._agents.resolve(args["agent"]), args["question_id"], args["answer"]
            )
            return "Answered."

        return text(await run())

    async def _interrupt(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self._act(args, self._agents.interrupt, "Interrupted.")

    async def _stop(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self._act(args, self._agents.stop, "Stopped.")

    async def _delete(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self._act(args, self._agents.delete, "Deleted.")

    async def _act(
        self, args: dict[str, Any], act: Callable[[str], Awaitable[None]], reply: str
    ) -> dict[str, Any]:
        async def run() -> str:
            await act(self._agents.resolve(args["agent"]))
            return reply

        return text(await run())


def _line(record: AgentRecord, now: float) -> str:
    open_questions = sum(question.answer is None for question in record.questions)
    questions = f"; {open_questions} open question(s)" if open_questions else ""
    if record.core is None:
        ago = _ago(now - (record.ended_ts or now))
        return f"recent · {record.heading} · finished {ago} ago{questions}"
    return f"{record.label} · {record.heading} · {record.status} · {record.task[:80]}{questions}"


def _ago(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def _entry(entry: AgentEntry, chars: int) -> str:
    match entry.kind:
        case "text":
            body = entry.text
        case "tool_call":
            body = f"calls {entry.tool} {entry.arguments}"
        case "tool_result":
            body = f"{entry.tool} returned{' an error' if entry.is_error else ''}: {entry.text}"
        case "message":
            body = f"message from {entry.sender}: {entry.text}"
        case "interrupted":
            body = "interrupted by the owner"
    return body[:chars]
