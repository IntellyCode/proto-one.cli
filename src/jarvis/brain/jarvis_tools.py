import base64
import time
from collections.abc import Callable
from typing import Any

import cv2
import numpy as np
from claude_agent_sdk import (
    McpSdkServerConfig,
    SdkMcpTool,
    ToolAnnotations,
    create_sdk_mcp_server,
    tool,
)

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.contracts import ListeningPort, MemoryOp, TaskPort, TaskRequest
from jarvis.ids import new_id
from jarvis.lexicon import Lexicon
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.turn_log import TurnLog

START_TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {
            "type": "string",
            "description": "The question, phrased so it stands alone without the conversation.",
        },
        "effort": {
            "type": "string",
            "enum": ["low", "medium", "high"],
            "description": (
                "low for a single lookup, medium for a synthesis across pages, high for hard "
                "research."
            ),
        },
        "kind": {
            "type": "string",
            "enum": ["answer", "research"],
            "description": "answer for a question with one answer, research for an open inquiry.",
        },
    },
    "required": ["question", "effort", "kind"],
}

TASK_STATUS_SCHEMA = {"type": "object", "properties": {}}

CANCEL_TASK_SCHEMA = {
    "type": "object",
    "properties": {"task_id": {"type": "string", "description": "The id of the task, K-..."}},
    "required": ["task_id"],
}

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

REMEMBER_SCHEMA = {
    "type": "object",
    "properties": {
        "about": {
            "type": "string",
            "enum": ["fact", "preference", "correction", "outcome", "other"],
            "description": (
                "fact about the speaker, their work or their world, a corrected fact included; "
                "preference for how you work or speak; correction of something you did; outcome "
                "of work done together; other."
            ),
        },
        "hint": {
            "type": "string",
            "description": (
                "A few words on what the request seems to concern, for example 'the main author "
                "of the paper we discussed'."
            ),
        },
    },
    "required": ["about"],
}

MUTE_SCHEMA = {"type": "object", "properties": {}}

LEXICON_CORRECT_SCHEMA = {
    "type": "object",
    "properties": {
        "heard": {
            "type": "string",
            "description": "The words as you heard them, for example 'nation'.",
        },
        "meant": {
            "type": "string",
            "description": "The name or term meant, spelled right, for example 'Knightian'.",
        },
    },
    "required": ["heard", "meant"],
}

LOOK_SCHEMA = {
    "type": "object",
    "properties": {
        "n": {
            "type": "integer",
            "minimum": 1,
            "maximum": 8,
            "description": "How many of the most recent camera frames to see, 1 to 8.",
        }
    },
    "required": ["n"],
}

READ_ONLY = ToolAnnotations(readOnlyHint=True)


class JarvisTools:
    """The in-process MCP server `jarvis` with the responder's tools.

    `start_task`, `task_status` and `cancel_task` drive background worker tasks through the task
    port; `recall_deep` searches every saved memory and past turn; `remember` marks the current
    turn as a request to remember with a `note` memory, which recall serves within the
    conversation and the sleep pass resolves at its end; `mute`, present with a listening port,
    closes the listening gate when the owner's words were meant for someone else;
    `lexicon_correct`, present with a lexicon, records the owner's correction of a heard
    name or term; `look`, present with a frame provider, returns recent camera frames as JPEG
    images. `conversation` returns the conversation id and turn id of the turn being answered,
    `frames(n)` returns up to `n` recent frames as `(timestamp, RGB uint8 array)` pairs, and
    `job_id` returns the job id of the current responder session.
    """

    def __init__(
        self,
        tasks: TaskPort,
        context: ContextAssembler,
        conversation: Callable[[], tuple[str | None, str | None]],
        frames: Callable[[int], list[tuple[float, np.ndarray]]] | None,
        memories: MemoryRepository,
        turns: TurnLog,
        embedder: Embedder,
        lexicon: Lexicon | None,
        job_id: Callable[[], str],
        listening: ListeningPort | None = None,
    ):
        self._tasks = tasks
        self._context = context
        self._conversation = conversation
        self._frames = frames
        self._memories = memories
        self._turns = turns
        self._embedder = embedder
        self._lexicon = lexicon
        self._job_id = job_id
        self._listening = listening
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "start_task",
                "Starts your own background research on a question about your sources, research "
                "or analysis; you keep talking while it runs.",
                START_TASK_SCHEMA,
            )(self._start_task),
            tool(
                "task_status",
                "Lists the queued and running worker tasks.",
                TASK_STATUS_SCHEMA,
                READ_ONLY,
            )(self._task_status),
            tool(
                "cancel_task",
                "Cancels a queued or running worker task.",
                CANCEL_TASK_SCHEMA,
            )(self._cancel_task),
            tool(
                "recall_deep",
                "Searches every saved memory, archived ones included, and the turns of all past "
                "conversations, optionally within a time range.",
                RECALL_DEEP_SCHEMA,
                READ_ONLY,
            )(self._recall_deep),
            tool(
                "remember",
                "Marks the current turn as something you were asked to remember, keeping the "
                "exact words; what it refers to is worked out from the conversation and kept.",
                REMEMBER_SCHEMA,
            )(self._remember),
        ]
        if listening is not None:
            self.tools.append(
                tool(
                    "mute",
                    "Stops listening when the words you just heard were meant for someone "
                    "else; you acknowledge it, say you will stop listening, then call this.",
                    MUTE_SCHEMA,
                )(self._mute)
            )
        if lexicon is not None:
            self.tools.append(
                tool(
                    "lexicon_correct",
                    'Records a correction of how you heard a name or term, as in "I said '
                    'Knightian, not nation", so you hear it right from now on.',
                    LEXICON_CORRECT_SCHEMA,
                )(self._lexicon_correct)
            )
        if frames is not None:
            self.tools.append(
                tool(
                    "look",
                    "Shows the most recent camera frames of the room, oldest first.",
                    LOOK_SCHEMA,
                    READ_ONLY,
                )(self._look)
            )

    @property
    def names(self) -> list[str]:
        """Returns the tool names, in server order."""
        return [definition.name for definition in self.tools]

    def server(self) -> McpSdkServerConfig:
        """Returns a new in-process MCP server named `jarvis` carrying the tools."""
        return create_sdk_mcp_server("jarvis", tools=self.tools)

    async def _start_task(self, args: dict[str, Any]) -> dict[str, Any]:
        conversation_id, turn_id = self._conversation()
        request = TaskRequest(
            task_id=new_id("K"),
            conversation_id=conversation_id,
            origin_turn_id=turn_id,
            question=args["question"],
            kind=args["kind"],
            effort=args["effort"],
            created_ts=time.time(),
        )
        record = await self._tasks.submit(request)
        if record.status == "failed":
            return _text(f"You could not start this research ({record.task_id}): {record.error}.")
        return _text(
            f"You are now researching this in the background ({record.task_id}, {record.status}, "
            f"effort {record.effort}); you will come back with what you find."
        )

    async def _task_status(self, args: dict[str, Any]) -> dict[str, Any]:
        lines = self._context.tasks(time.time())
        return _text("\n".join(lines) if lines else "No tasks are queued or running.")

    async def _cancel_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = args["task_id"]
        if await self._tasks.cancel(task_id):
            return _text(f"Task {task_id} is cancelled.")
        return _text(f"Task {task_id} is no longer active.")

    async def _recall_deep(self, args: dict[str, Any]) -> dict[str, Any]:
        block = await self._context.recall_deep(args["query"], args.get("since"), args.get("until"))
        return _text(block)

    async def _remember(self, args: dict[str, Any]) -> dict[str, Any]:
        conversation_id, turn_id = self._conversation()
        turn = await self._turns.get(turn_id)
        note = MemoryOp(
            op="add",
            kind="note",
            target_id=None,
            text=turn.text,
            attrs={
                "about": args["about"],
                "hint": args.get("hint"),
                "quote": turn.text,
                "turn_id": turn_id,
                "conversation_id": conversation_id,
            },
            importance=0.9,
            confidence=1.0,
            source_turn_ids=[turn_id],
            scope=None,
        )
        vectors = await self._embedder.documents([turn.text])
        await self._memories.apply(
            [note], author="responder", run_id=self._job_id(), vectors=vectors
        )
        return _text("Marked.")

    async def _mute(self, args: dict[str, Any]) -> dict[str, Any]:
        self._listening.request_mute("said_for_else")
        return _text("You will stop listening when this reply ends.")

    async def _lexicon_correct(self, args: dict[str, Any]) -> dict[str, Any]:
        _, turn_id = self._conversation()
        return _text(await self._lexicon.correct_now(args["heard"], args["meant"], turn_id))

    async def _look(self, args: dict[str, Any]) -> dict[str, Any]:
        frames = sorted(self._frames(args["n"]), key=lambda frame: frame[0])
        if not frames:
            return _text("No camera frames are available.")
        now = time.time()
        ages = ", ".join(f"{now - ts:.1f} s" for ts, _ in frames)
        images = [
            {"type": "image", "data": _jpeg(pixels), "mimeType": "image/jpeg"}
            for _, pixels in frames
        ]
        caption = f"{len(frames)} camera frames, oldest first, taken {ages} ago."
        return {"content": [{"type": "text", "text": caption}, *images]}


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _jpeg(rgb: np.ndarray) -> str:
    _, encoded = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    return base64.b64encode(encoded.tobytes()).decode()
