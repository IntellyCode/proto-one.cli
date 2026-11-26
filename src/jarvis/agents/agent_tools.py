from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentEntry, AgentRecord
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text

if TYPE_CHECKING:
    from jarvis.agents.agents import Agents

EFFORT_GUIDANCE = (
    "model picks what the agent knows and judges with; effort picks how long it deliberates. "
    "Medium fits nearly every task. Low suits a task that needs a strong model's knowledge with "
    "little deliberation: a lookup or a direct edit given to Opus. High suits a task whose first "
    "answer is often wrong: an unknown cause to diagnose, a proof, a design bound by many "
    "constraints; it pairs with Opus or Sonnet. Haiku runs at low or medium."
)
_AGENT = {
    "type": "string",
    "description": "The agent's name, its id, or the first 8 characters of its id.",
}
_START_SCHEMA = {
    "type": "object",
    "properties": {
        "task": {
            "type": "string",
            "description": "The brief: the goal, the files involved, and what the agent returns.",
        },
        "name": {"type": "string", "description": "A short name; empty derives one from the task."},
        "model": {"type": "string", "enum": ["haiku", "sonnet", "opus"]},
        "effort": {"type": "string", "enum": ["low", "medium", "high"]},
    },
    "required": ["task"],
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


class AgentTools:
    """System 1's tools for Jarvis's agents, served by the `jarvis` server.

    `agent_start` opens an agent on a brief, `agent_list` lists the agents, `agent_read` shows an
    agent's status, report, open questions and latest entries, `agent_message` sends a message,
    `agent_answer` answers a question of an agent, `agent_interrupt` cuts the running query,
    `agent_stop` closes the process, `agent_resume` reopens a stopped agent with a message and
    `agent_delete` drops an agent. A refusal of `Agents` answers as the tool's reply.
    """

    def __init__(self, agents: "Agents", config: AgentsConfig):
        self._agents = agents
        self._config = config
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "agent_start",
                "Starts an agent: a Claude Code session that works on one task while the "
                f"conversation goes on. {EFFORT_GUIDANCE}",
                _START_SCHEMA,
            )(self._start),
            tool(
                "agent_list",
                "Lists the agents with status, task and open questions.",
                EMPTY_SCHEMA,
                READ_ONLY,
            )(self._list),
            tool(
                "agent_read",
                "Reads one agent: status, report, open questions and its latest entries.",
                _READ_SCHEMA,
                READ_ONLY,
            )(self._read),
            tool(
                "agent_message",
                "Sends a message to a running or idle agent.",
                _MESSAGE_SCHEMA,
            )(self._message),
            tool(
                "agent_answer",
                "Answers a question an agent put through escalate.",
                _ANSWER_SCHEMA,
            )(self._answer),
            tool(
                "agent_interrupt",
                "Cuts the query an agent runs; the agent turns idle and resumes on a message.",
                _AGENT_SCHEMA,
            )(self._interrupt),
            tool("agent_stop", "Closes an agent's process.", _AGENT_SCHEMA)(self._stop),
            tool(
                "agent_resume",
                "Reopens a stopped, failed or idle agent from its session and sends it a message.",
                _MESSAGE_SCHEMA,
            )(self._resume),
            tool("agent_delete", "Stops an agent and drops it.", _AGENT_SCHEMA)(self._delete),
        ]

    async def _start(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            record = await self._agents.start(
                args["task"], args.get("name"), args.get("model"), args.get("effort")
            )
            if record.status == "failed":
                return f"Agent {record.name} failed to start: {record.error}"
            return f"Agent {record.name} ({record.short_id}) runs on {record.model}."

        return await _answer(run)

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        records = self._agents.snapshot()
        if not records:
            return text("No agents.")
        return text("\n".join(_line(record) for record in records))

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            agent_id = self._agents.resolve(args["agent"])
            count = min(args.get("count") or self._config.read_count, self._config.read_max)
            record = self._agents.record(agent_id)
            entries = (await self._agents.entries(agent_id))[-count:]
            lines = [_line(record)]
            if record.report:
                lines.append(f"Report: {record.report}")
            lines += [
                f"Question {q.question_id}{' (blocking)' if q.blocking else ''}: {q.question} "
                f"Default: {q.default}"
                for q in record.questions
                if q.answer is None
            ]
            lines += [_entry(entry, self._config.read_chars) for entry in entries]
            return "\n".join(lines)

        return await _answer(run)

    async def _message(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            await self._agents.message(self._agents.resolve(args["agent"]), args["text"], "jarvis")
            return "Sent."

        return await _answer(run)

    async def _answer(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            await self._agents.answer(
                self._agents.resolve(args["agent"]), args["question_id"], args["answer"]
            )
            return "Answered."

        return await _answer(run)

    async def _interrupt(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self._act(args, self._agents.interrupt, "Interrupted.")

    async def _stop(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self._act(args, self._agents.stop, "Stopped.")

    async def _delete(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self._act(args, self._agents.delete, "Deleted.")

    async def _resume(self, args: dict[str, Any]) -> dict[str, Any]:
        async def run() -> str:
            await self._agents.resume(self._agents.resolve(args["agent"]), args["text"], "jarvis")
            return "Resumed."

        return await _answer(run)

    async def _act(
        self, args: dict[str, Any], act: Callable[[str], Awaitable[None]], reply: str
    ) -> dict[str, Any]:
        async def run() -> str:
            await act(self._agents.resolve(args["agent"]))
            return reply

        return await _answer(run)


async def _answer(run: Callable[[], Awaitable[str]]) -> dict[str, Any]:
    try:
        return text(await run())
    except ValueError as error:
        return text(str(error))


def _line(record: AgentRecord) -> str:
    open_questions = sum(question.answer is None for question in record.questions)
    questions = f"; {open_questions} open question(s)" if open_questions else ""
    head = f"{record.name} ({record.short_id}) {record.status} on {record.model}"
    return f"{head}: {record.task[:80]}{questions}"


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
    return body[:chars]
