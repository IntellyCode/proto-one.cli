from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.task_admission import TaskAdmission
from jarvis.brain.task_origin import TaskOrigin
from jarvis.brain.task_tools import TaskTools
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    HandoverState,
    TaskPort,
    Thought,
    ThoughtPort,
)
from jarvis.memory.thought_repository import ThoughtStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.reflection.calibration import Calibration
from jarvis.reflection.reflection_loop import ReflectionLoop
from jarvis.reflection.reflection_prompt import ReflectionPrompt
from jarvis.reflection.reflection_session import ReflectionSession
from jarvis.reflection.reflection_tools import ReflectionTools
from jarvis.reflection.room_log import RoomLog
from jarvis.reflection.task_routing import TaskRouting
from jarvis.reflection.thought_queue import ThoughtQueue
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.turns.speaker_runs import SpeakerRuns

if TYPE_CHECKING:
    from jarvis.skills.skills import Skills


class Reflector:
    """System 2: the silent Opus session that reasons about the room and passes thoughts.

    It wires the room log, the thought queue, the task routing, the tools, the session and the
    loop. `thoughts` is the `ThoughtPort` System 1 reads. `start()` begins listening to the bus
    and `close()` ends the session. `snapshot()` returns the session history with the queued
    thoughts as JSON in `pending`, the task subscriptions in `subscribed` and the unread room
    lines in `room`; `restore()` sets them again and opens `conversation_id`.

    Args:
        config: The application config; `reflection` and `paths.wiki_dir` configure the session.
        policy: Writes the settings file that holds the session's deny rules.
        gateway: The Claude gateway.
        bus: The event bus.
        store: The thought store.
        calibration: Builds the owner's principles and the calibration block of the session
            prompt.
        tasks: The task port, shared with System 1.
        prompts: The prompt library, which renders `reflect.md`.
        constitution: Returns the constitution sections of `core.md`.
        blocks: Returns the `[Core]` lines of the learned principles, the learned part of the
            session prompt.
        summarise: Folds earlier lines into the handover summary.
        recall: Searches every saved memory and past turn.
        turns: The turn log, which names the user turn a started task serves.
        speakers: The `SpeakerRuns` of each voice turn, which tells whether that turn is the
            owner's own.
        owner: The owner's name, which the writing-task line names the owner by.
        last_step: Returns the time and line of a running task's latest step.
        extra: Tools served beside System 2's own.
        lines: Sources of further room lines for each pass, each read at the pass time.
        wait: Stores an expired background thought as a finding that waits for its moment.
        skills: The skills, whose menu joins the session prompt and whose names `start_task`
            takes.
    """

    def __init__(
        self,
        config: JarvisConfig,
        policy: WorkerPolicy,
        gateway: ClaudeGateway,
        bus: EventBus,
        store: ThoughtStore,
        calibration: Calibration,
        tasks: TaskPort,
        prompts: PromptLibrary,
        constitution: Callable[[], str],
        blocks: Callable[[], Awaitable[list[str]]],
        summarise: Callable[[str | None, list[str], str], Awaitable[str | None]],
        recall: Callable[[str, str | None, str | None], Awaitable[str]],
        *,
        turns: TurnLog,
        speakers: SpeakerRuns | None = None,
        owner: OwnerName | None = None,
        last_step: Callable[[str], tuple[float, str] | None] | None = None,
        extra: Sequence[SdkMcpTool[Any]] = (),
        lines: Sequence[Callable[[float], Awaitable[list[str]]]] = (),
        wait: Callable[[str, str, str], Awaitable[Any]] | None = None,
        skills: "Skills | None" = None,
    ):
        log = RoomLog()
        self._log = log
        self._queue = ThoughtQueue(store, bus, wait=wait)
        self._routing = TaskRouting(tasks, log, last_step=last_step)
        holder: list[ReflectionTools] = []

        async def origin() -> TaskOrigin:
            return await holder[0].origin()

        task_tools = TaskTools(
            tasks,
            TaskAdmission(
                root=config.paths.wiki_dir,
                trusted=policy.trusted(),
                auto=config.claude.permissions == "auto",
            ),
            OwnerTurn(turns, speakers),
            origin,
            "reflection",
            owner_label="the owner" if owner is None else owner.label,
            skills=skills,
        )
        tools = ReflectionTools(
            config.reflection,
            self._queue,
            tasks,
            self._routing,
            turns,
            task_tools,
            recall,
            extra=extra,
        )
        holder.append(tools)
        prompt = ReflectionPrompt(
            prompts, constitution, blocks, calibration, config.paths.data_dir / "run", skills
        )
        self._session = ReflectionSession(
            gateway,
            config.reflection,
            tools,
            prompt,
            config.paths.wiki_dir,
            summarise,
            deny=policy.deny(),
            settings=policy.write("read", writes=False),
        )
        self._loop = ReflectionLoop(
            bus, self._session, tools, log, self._routing, self._queue, lines=lines
        )

    @property
    def thoughts(self) -> ThoughtPort:
        """Returns the queue of passed thoughts."""
        return self._queue

    def start(self):
        """Starts listening to the bus."""
        self._loop.start()

    async def close(self):
        """Cancels the pass in flight and closes the session."""
        await self._loop.close()

    def snapshot(self) -> HandoverState:
        """Returns the history, the queued thoughts, the subscriptions and the room lines."""
        state = self._session.snapshot()
        state.pending = [thought.model_dump_json() for thought in self._queue.queued]
        state.subscribed = self._routing.subscribed
        state.room = [*self._loop.notes, *self._log.pending()]
        return state

    def restore(self, state: HandoverState, conversation_id: str | None = None):
        """Sets the history, the queued thoughts, the subscriptions and the room lines."""
        self._session.restore(state)
        self._queue.restore([Thought.model_validate_json(raw) for raw in state.pending])
        self._routing.restore(state.subscribed)
        self._loop.set_conversation(conversation_id or "")
        self._log.append(state.room)
