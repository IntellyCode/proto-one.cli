import asyncio
import base64
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import cv2
import numpy as np
from claude_agent_sdk import (
    McpSdkServerConfig,
    SdkMcpTool,
    create_sdk_mcp_server,
    tool,
)
from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.recall_schema import RECALL_DEEP_DESCRIPTION, RECALL_DEEP_SCHEMA
from jarvis.brain.task_tools import TaskTools
from jarvis.contracts import ListeningPort, MemoryOp, PeoplePort, TaskPort
from jarvis.lexicon import Lexicon
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.turn_log import TurnLog
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text
from jarvis.turns.speaker_runs import SpeakerRuns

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
        "pin": {
            "type": "boolean",
            "description": (
                "True when the owner asks you to always remember it or to keep it in mind at "
                "all times."
            ),
        },
    },
    "required": ["about"],
}

INTRODUCE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "The new person's name, for example 'Varga'."},
        "label": {
            "type": "string",
            "description": (
                "Only for a voice heard now as a guest, or a person still without a name: the "
                "label it carries in your lines, for example 'Guest 7' or 'the owner'. Give the "
                "name alone for a person whose words came under another person's label."
            ),
        },
    },
    "required": ["name"],
}

CORRECT_SPEAKER_SCHEMA = {
    "type": "object",
    "properties": {
        "said_by": {
            "type": "string",
            "description": (
                "The name of the known person who really spoke, for example 'Angela'. Leave it "
                "out when the words came from a guest you have no name for."
            ),
        },
        "turn": {
            "type": "string",
            "enum": ["this", "previous", "every_turn_of"],
            "description": (
                "this for the turn you are answering, previous for the spoken turns just before "
                "it (count of them), every_turn_of for every turn of this conversation that "
                "carried the guest or unnamed label heard_as."
            ),
        },
        "count": {
            "type": "integer",
            "minimum": 1,
            "description": "With previous, how many spoken turns before this one; 1 by default.",
        },
        "heard_as": {
            "type": "string",
            "description": (
                "With every_turn_of, the guest or unnamed label those turns carried in your "
                "lines, for example 'Guest 3'. Turns heard under a named person you name with "
                "previous and count."
            ),
        },
    },
    "required": ["turn"],
}

FORGET_PERSON_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "The name of the person to forget."},
    },
    "required": ["name"],
}

FORGET_VOICE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "The name of the person whose voice to clear."},
    },
    "required": ["name"],
}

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


class JarvisTools:
    """The in-process MCP server `jarvis` with the responder's tools.

    `task_tools` serves `start_task`, `task_result`, `message_task`, `cancel_task`,
    `relaunch_task` and `answer_task`, which drive background worker tasks through the task
    port; `task_status` lists the tasks System 1 started; `recall_deep` searches every saved
    memory and past turn; `remember` marks the current
    turn as a request to remember with a `note` memory, which recall serves within the
    conversation and the sleep pass resolves at its end; `mute`, present with a listening port,
    closes the listening gate after a false wake or at a request to stop listening;
    `lexicon_correct`, present with a lexicon, records the owner's correction of a heard
    name or term; `introduce`, `correct_speaker`, `forget_voice` and `forget_person`, present
    with `people`, create a new named person or name a guest's voice, move turns and their clips
    to the known person who spoke them or to a guest, clear a person's voice profile on the
    owner's own turn (`OwnerTurn` over `speakers`), and delete a person with their voice
    profile; `look`, present with a
    frame provider, returns recent camera frames as JPEG images. `conversation` returns the
    conversation id and turn id of the turn being answered, `frames(n)` returns up to `n` recent
    frames as `(timestamp, RGB uint8 array)` pairs, and `job_id` returns the job id of the current
    responder session. `extra` tools are served beside these under the same hold and the
    same `on_action` report. `remember` writes its note only while the conversation is on the
    record. Every call logs one INFO line, `Tool <name> returned: <text>`, with the first 300
    characters of its result text. A handler that raises is logged with its traceback at ERROR
    and answers `The tool failed: <error>`; `on_action` hears successful calls only.

    Every call waits for `hold`, the commit of a reply started at a pause: it runs once `hold`
    resolves true and stays undone when it resolves false. Each call that runs reports
    `on_action(name, args, result)` with the text of its result.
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
        on_action: Callable[[str, dict[str, Any], str], None],
        listening: ListeningPort | None = None,
        people: PeoplePort | None = None,
        *,
        task_tools: TaskTools,
        speakers: SpeakerRuns | None = None,
        extra: Sequence[SdkMcpTool[Any]] = (),
        off_record: Callable[[], bool] = lambda: False,
    ):
        self._on_action = on_action
        self.hold: asyncio.Future[bool] | None = None
        self._people = people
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
        self._off_record = off_record
        self._owner = OwnerTurn(turns, speakers)
        self.tools: list[SdkMcpTool[Any]] = [
            *task_tools.tools(),
            tool(
                "task_status",
                "Lists the queued and running worker tasks you started.",
                EMPTY_SCHEMA,
                READ_ONLY,
            )(self._task_status),
            tool(
                "recall_deep",
                RECALL_DEEP_DESCRIPTION,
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
                    "Stops you listening at the end of this reply. Call it, with no text, when the "
                    "speech in front of you belongs elsewhere: dictation to "
                    "another program, a call, people talking among themselves, a text read aloud. "
                    "Call it after a few words when someone asks you to stop listening. Your name "
                    "followed by a comma brings you back.",
                    EMPTY_SCHEMA,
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
        if people is not None:
            self.tools += [
                tool(
                    "introduce",
                    "Creates a new person when someone gives a name you know nobody by, as in "
                    '"I\'m Z" or "this is my colleague, Varga". With label, the voice you hear now '
                    "as a guest, or a person still without a name, takes that name and keeps its "
                    "voice. Every person who already has a name keeps it; words heard under the "
                    "wrong person go to correct_speaker.",
                    INTRODUCE_SCHEMA,
                )(self._introduce),
                tool(
                    "correct_speaker",
                    "Moves turns, with their voice clips, to the known person who really spoke "
                    'them, when someone corrects whose words they were, as in "that was me, '
                    'Angela", "it was Sam" or "Guest 3 was me all along". The person they were '
                    "heard as keeps their name, their voice and their other turns. A speaker "
                    "new to you gets introduce with their name first. When the words came from "
                    'a guest you have no name for, as in "that wasn\'t Maya", leave out said_by: '
                    "the clips leave the person they were heard as and the turns go to a guest.",
                    CORRECT_SPEAKER_SCHEMA,
                )(self._correct_speaker),
                tool(
                    "forget_voice",
                    "Clears a person's voice profile so you learn their voice afresh from new "
                    "speech; the person, their name and their turns stay. Call it when a person "
                    "asks to clear their own voice, or when the owner asks for anyone's; it runs "
                    "on the owner's own turn.",
                    FORGET_VOICE_SCHEMA,
                )(self._forget_voice),
                tool(
                    "forget_person",
                    "Deletes a person and their voice profile when they ask to be forgotten.",
                    FORGET_PERSON_SCHEMA,
                )(self._forget_person),
            ]
        if frames is not None:
            self.tools.append(
                tool(
                    "look",
                    "Shows the most recent camera frames of the room, oldest first.",
                    LOOK_SCHEMA,
                    READ_ONLY,
                )(self._look)
            )
        self.tools += list(extra)
        for definition in self.tools:
            definition.handler = self._run(definition.name, definition.handler)

    def _run(
        self, name: str, handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
    ) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
        """Returns `handler` run once `hold` resolves true and reported through `on_action`."""

        async def run(args: dict[str, Any]) -> dict[str, Any]:
            if self.hold is not None and not await asyncio.shield(self.hold):
                held = text("The person went on speaking; this call stays undone.")
                logger.info("Tool {} returned: {}", name, _result_text(held)[:300])
                return held
            try:
                result = await handler(args)
            except Exception as exc:
                logger.exception("Tool {} raised with {}", name, args)
                failed = text(f"The tool failed: {exc}")
                logger.info("Tool {} returned: {}", name, _result_text(failed)[:300])
                return failed
            reply = _result_text(result)
            logger.info("Tool {} returned: {}", name, reply[:300])
            self._on_action(name, args, reply)
            return result

        return run

    @property
    def names(self) -> list[str]:
        """Returns the tool names, in server order."""
        return [definition.name for definition in self.tools]

    def server(self) -> McpSdkServerConfig:
        """Returns a new in-process MCP server named `jarvis` carrying the tools."""
        return create_sdk_mcp_server("jarvis", tools=self.tools)

    async def _task_status(self, args: dict[str, Any]) -> dict[str, Any]:
        lines = self._context.tasks(time.time())
        return text("\n".join(lines) if lines else "No tasks are queued or running.")

    async def _recall_deep(self, args: dict[str, Any]) -> dict[str, Any]:
        block = await self._context.recall_deep(args["query"], args.get("since"), args.get("until"))
        return text(block)

    async def _remember(self, args: dict[str, Any]) -> dict[str, Any]:
        if self._off_record():
            return text(
                "The conversation is off the record, so this stays in the conversation; "
                "tell them so in a few words."
            )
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
                "pinned": bool(args.get("pin", False)),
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
        return text(
            "Saved. You already said so; the reply ends here unless more was asked."
        )

    async def _mute(self, args: dict[str, Any]) -> dict[str, Any]:
        logger.info("Mind mutes itself: the speech is meant for someone else")
        self._listening.request_mute("said_for_else")
        return text("Listening stops when this reply ends; the reply ends here.")

    async def _introduce(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            person = await self._people.introduce(args["name"], args.get("label"))
        except ValueError as refusal:
            return text(str(refusal))
        return text(
            f"You know {person.name} from now on. "
            "You already said so; the reply ends here unless more was asked."
        )

    async def _correct_speaker(self, args: dict[str, Any]) -> dict[str, Any]:
        conversation_id, turn_id = self._conversation()
        current = await self._turns.get(turn_id)
        spoken = [
            record
            for record in await self._turns.conversation(conversation_id)
            if record.speaker == "user"
        ]
        match args["turn"]:
            case "this":
                turns = [current]
            case "previous":
                count = args.get("count", 1)
                turns = [record for record in spoken if record.t_start < current.t_start][-count:]
                if not turns:
                    return text("This is the first turn of the conversation.")
            case "every_turn_of":
                label = args["heard_as"].casefold()
                if any(p.name and p.name.casefold() == label for p in self._people.roster):
                    return text("Name the turns with previous and count.")
                turns = [
                    record
                    for record in spoken
                    if record.utterance_id
                    and any(
                        heard.display.casefold() == label
                        for heard in self._people.labels(record.utterance_id)
                    )
                ]
                if not turns:
                    return text(f"No turn of this conversation carried {args['heard_as']}.")
        said_by = args.get("said_by")
        if await self._people.correct_speaker(said_by, turns) is None:
            return text(
                f"You know nobody named {said_by} yet. Call introduce with name "
                f"{said_by} alone, then correct_speaker again."
            )
        spoke = "that turn" if len(turns) == 1 else f"those {len(turns)} turns"
        speaker = "a guest you have no name for" if said_by is None else said_by
        return text(
            f"Recorded: {speaker} spoke {spoke}. "
            "You already said so; the reply ends here unless more was asked."
        )

    async def _forget_voice(self, args: dict[str, Any]) -> dict[str, Any]:
        _, turn_id = self._conversation()
        if not await self._owner.holds(turn_id):
            return text(
                "Clearing a voice follows the owner's own request; this one came from another "
                "voice."
            )
        if await self._people.forget_voice(args["name"]):
            return text(
                f"{args['name']}'s voice is cleared and learns afresh from new speech. "
                "You already said so; the reply ends here unless more was asked."
            )
        return text(f"You know nobody named {args['name']}.")

    async def _forget_person(self, args: dict[str, Any]) -> dict[str, Any]:
        if await self._people.forget_person(args["name"]):
            return text(
                f"{args['name']} and their voice are forgotten. "
                "You already said so; the reply ends here unless more was asked."
            )
        return text(f"You know nobody named {args['name']}.")

    async def _lexicon_correct(self, args: dict[str, Any]) -> dict[str, Any]:
        _, turn_id = self._conversation()
        return text(await self._lexicon.correct_now(args["heard"], args["meant"], turn_id))

    async def _look(self, args: dict[str, Any]) -> dict[str, Any]:
        frames = sorted(self._frames(args["n"]), key=lambda frame: frame[0])
        if not frames:
            return text("No camera frames are available.")
        now = time.time()
        ages = ", ".join(f"{now - ts:.1f} s" for ts, _ in frames)
        images = [
            {"type": "image", "data": _jpeg(pixels), "mimeType": "image/jpeg"}
            for _, pixels in frames
        ]
        caption = f"{len(frames)} camera frames, oldest first, taken {ages} ago."
        return {"content": [{"type": "text", "text": caption}, *images]}


def _result_text(result: dict[str, Any]) -> str:
    return "\n".join(part["text"] for part in result["content"] if part["type"] == "text")


def _jpeg(rgb: np.ndarray) -> str:
    _, encoded = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    return base64.b64encode(encoded.tobytes()).decode()
