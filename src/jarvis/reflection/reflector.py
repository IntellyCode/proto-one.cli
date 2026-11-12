from collections.abc import Awaitable, Callable

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import HandoverState, TaskPort, Thought, ThoughtPort
from jarvis.memory.thought_repository import ThoughtStore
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


class Reflector:
    """System 2: the silent Opus session that reasons about the room and passes thoughts.

    It wires the room log, the thought queue, the task routing, the tools, the session and the
    loop. `thoughts` is the `ThoughtPort` System 1 reads. `start()` begins listening to the bus
    and `close()` ends the session. `snapshot()` returns the session history with the queued
    thoughts as JSON in `pending`, the task subscriptions in `subscribed` and the unread room
    lines in `room`; `restore()` sets them again and opens `conversation_id`.

    Args:
        config: The application config; `reflection` and `paths.wiki_dir` configure the session.
        gateway: The Claude gateway.
        bus: The event bus.
        store: The thought store.
        calibration: Builds the owner's principles and the calibration block of the session
            prompt.
        tasks: The task port, shared with System 1.
        prompts: The prompt library, which renders `reflect.md`.
        constitution: Returns the constitution sections of `core.md`.
        blocks: Returns the `[Core]` and `[Index]` parts of the session prompt, in order.
        summarise: Folds earlier lines into the handover summary.
        recall: Searches every saved memory and past turn.
    """

    def __init__(
        self,
        config: JarvisConfig,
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
    ):
        log = RoomLog()
        self._log = log
        self._queue = ThoughtQueue(store, bus)
        self._routing = TaskRouting(tasks, log)
        tools = ReflectionTools(config.reflection, self._queue, tasks, self._routing, recall)
        prompt = ReflectionPrompt(
            prompts, constitution, blocks, calibration, config.paths.data_dir / "run"
        )
        self._session = ReflectionSession(
            gateway, config.reflection, tools, prompt, config.paths.wiki_dir, summarise
        )
        self._loop = ReflectionLoop(bus, self._session, tools, log, self._routing, self._queue)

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
