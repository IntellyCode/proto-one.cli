import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from claude_agent_sdk import (
    McpSdkServerConfig,
    SdkMcpTool,
    ToolAnnotations,
    create_sdk_mcp_server,
    tool,
)
from loguru import logger

from jarvis.brain.task_origin import TaskOrigin
from jarvis.brain.task_schema import TASK_ID_SCHEMA
from jarvis.brain.task_tools import TaskTools
from jarvis.config.reflection_config import ReflectionConfig
from jarvis.contracts import TaskPort, Thought
from jarvis.ids import new_id
from jarvis.memory.turn_log import TurnLog
from jarvis.reflection.task_routing import TaskRouting
from jarvis.reflection.thought_queue import ThoughtQueue

PASS_THOUGHT_SCHEMA = {
    "type": "object",
    "properties": {
        "level": {
            "type": "string",
            "enum": ["second", "background"],
            "description": (
                "second for something already said or done that is wrong and matters to the "
                "person; background for what makes the next answer better."
            ),
        },
        "text": {
            "type": "string",
            "description": "The thought, in the first person, as one or two sentences.",
        },
        "grounds": {
            "type": "string",
            "description": (
                "Required for level second: the evidence outside your own reasoning, a tool "
                "result, a stored record or a person's own words in the lines."
            ),
        },
    },
    "required": ["level", "text"],
}

EMPTY_SCHEMA = {"type": "object", "properties": {}}

RECALL_DEEP_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "What to search the saved memories for."},
        "since": {
            "type": "string",
            "description": "Earliest creation time, ISO 8601 local, for example 2026-11-04T00:00.",
        },
        "until": {
            "type": "string",
            "description": "Latest creation time, ISO 8601 local, for example 2026-11-05T23:59.",
        },
    },
    "required": ["query"],
}

READ_ONLY = ToolAnnotations(readOnlyHint=True)


class ReflectionTools:
    """The in-process MCP server `jarvis` with System 2's tools.

    `pass_thought` is the one way anything reaches System 1: it stores the thought through the
    `ThoughtQueue` and a `second` thought needs `grounds`. `task_tools` serves the task tools
    both selves use. `tasks` lists every task of the run, `subscribe` makes the result of a
    System 1 task start a pass, and `recall_deep` searches every saved memory and past turn
    through `recall`. `extra` tools are served beside these. `begin`
    opens a pass for a conversation, with `as_of_turn_id` the latest assistant turn System 2 has
    read; `passed` holds the thoughts of the current pass.
    """

    def __init__(
        self,
        config: ReflectionConfig,
        thoughts: ThoughtQueue,
        tasks: TaskPort,
        routing: TaskRouting,
        turns: TurnLog,
        task_tools: TaskTools,
        recall: Callable[[str, str | None, str | None], Awaitable[str]],
        clock: Callable[[], float] = time.time,
        extra: Sequence[SdkMcpTool[Any]] = (),
    ):
        self._config = config
        self._thoughts = thoughts
        self._tasks = tasks
        self._routing = routing
        self._recall = recall
        self._clock = clock
        self._turns = turns
        self._conversation_id = ""
        self._as_of_turn_id = ""
        self.passed: list[Thought] = []
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "pass_thought",
                "Passes a thought to the quick self, your only channel to the room. Level second "
                "steers it at once about something already said or done; level background rides "
                "with its next turn.",
                PASS_THOUGHT_SCHEMA,
            )(self._pass_thought),
            *task_tools.tools(),
            tool(
                "tasks",
                "Lists every task of this run with its exact state, started by you or the quick "
                "self.",
                EMPTY_SCHEMA,
                READ_ONLY,
            )(self._list_tasks),
            tool(
                "subscribe",
                "Makes the result of a task of the quick self start one of your passes, beside "
                "its own delivery.",
                TASK_ID_SCHEMA,
            )(self._subscribe),
            tool(
                "recall_deep",
                "Searches every saved memory, archived ones included, and the turns of all past "
                "conversations, optionally within a time range.",
                RECALL_DEEP_SCHEMA,
                READ_ONLY,
            )(self._recall_deep),
        ]
        self.tools += list(extra)

    @property
    def names(self) -> list[str]:
        """Returns the tool names, in server order."""
        return [definition.name for definition in self.tools]

    def server(self) -> McpSdkServerConfig:
        """Returns a new in-process MCP server named `jarvis` carrying the tools."""
        return create_sdk_mcp_server("jarvis", tools=self.tools)

    def begin(self, conversation_id: str, as_of_turn_id: str):
        """Opens a pass for a conversation with its latest read assistant turn."""
        self._conversation_id = conversation_id
        self._as_of_turn_id = as_of_turn_id
        self.passed = []

    async def _pass_thought(self, args: dict[str, Any]) -> dict[str, Any]:
        level, grounds = args["level"], args.get("grounds")
        if level == "second":
            if not grounds:
                return _text(
                    "A second thought names grounds outside your own reasoning: a tool result, a "
                    "stored record or a person's own words in the lines. Name them, or pass the "
                    "thought as background."
                )
        thought = Thought(
            thought_id=new_id("R"),
            conversation_id=self._conversation_id,
            level=level,
            text=args["text"],
            grounds=grounds if level == "second" else None,
            as_of_turn_id=self._as_of_turn_id,
            fate="queued",
            created_ts=self._clock(),
        )
        await self._thoughts.add(thought)
        self.passed.append(thought)
        logger.info("Reflection passed {} thought {}: {}", level, thought.thought_id, args["text"])
        return _text(f"Passed as {thought.thought_id}.")

    async def origin(self) -> TaskOrigin:
        """Returns the conversation, origin turn and requester turn of the current pass."""
        return TaskOrigin(
            conversation_id=self._conversation_id,
            origin_turn_id=self._as_of_turn_id or None,
            requester_turn_id=await self._user_turn_id(),
        )

    async def _user_turn_id(self) -> str | None:
        """Returns the latest user turn before the assistant turn the pass reads."""
        turns = await self._turns.conversation(self._conversation_id)
        assistant = next(
            (turn for turn in turns if turn.turn_id == self._as_of_turn_id), None
        )
        if assistant is None:
            return None
        earlier = [
            turn
            for turn in turns
            if turn.speaker == "user" and turn.t_start < assistant.t_start
        ]
        return earlier[-1].turn_id if earlier else None

    async def _list_tasks(self, args: dict[str, Any]) -> dict[str, Any]:
        return _text(self._routing.listing(self._clock()))

    async def _subscribe(self, args: dict[str, Any]) -> dict[str, Any]:
        record = self._record(args["task_id"])
        if record is None:
            return _text(f"No task {args['task_id']} exists in this run.")
        if record.status not in ("queued", "running"):
            return _text(f"Task {record.task_id} has {record.status}; task_result returns it.")
        self._routing.subscribe(record.task_id)
        return _text(f"Its result will start a pass of yours: {record.task_id}.")

    async def _recall_deep(self, args: dict[str, Any]) -> dict[str, Any]:
        return _text(await self._recall(args["query"], args.get("since"), args.get("until")))

    def _record(self, task_id: str):
        return next((r for r in self._tasks.all() if r.task_id == task_id), None)


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
