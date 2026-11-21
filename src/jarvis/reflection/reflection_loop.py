import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence

from loguru import logger

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.contracts import (
    ConversationEnded,
    ExchangeRecorded,
    SessionFinished,
    SignalLine,
    SystemStatusChanged,
    ThoughtResolved,
    TurnRecord,
    TurnRecorded,
    WorkerEvent,
    WorkerNotice,
)
from jarvis.reflection.reflection_session import ReflectionSession
from jarvis.reflection.reflection_tools import ReflectionTools
from jarvis.reflection.room_log import RoomLog
from jarvis.reflection.task_routing import ENDED, TaskRouting
from jarvis.reflection.thought_queue import ThoughtQueue
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.signal_renderer import SignalRenderer

RENDERER = SignalRenderer()
FATES = {
    "voiced": "the quick self said it aloud",
    "declined": "the quick self weighed it and replied with nothing",
    "absorbed": "it reached the quick self with a turn",
    "expired": "the conversation ended before it reached a turn",
}


class ReflectionLoop:
    """Starts System 2's passes from the bus.

    A pass starts when System 1's generation ends (`ExchangeRecorded`), when a task System 2
    started ends, and when a System 1 task System 2 subscribed to ends. A worker notice enters
    the room log; a question notice opens its task's conversation and starts a pass. One pass
    runs at a time; a trigger that arrives meanwhile sets a flag, and one follow-up pass covers
    everything new. A pass sends one message: the `[Tasks]` tally, the lines each source in
    `lines` returns at the pass time, the `[Reflection]` fate lines and interrupted
    `[Said aloud]` lines gathered since the last pass, then the room log lines after the
    cursor. The cursor and the gathered lines move once the pass completes.
    `ThoughtResolved` writes the fate and the voicing turn to the store. A task result that
    arrives while no conversation is open starts no pass. A conversation's end, a usage pause
    and `close()` cancel the pass in flight; the end of a conversation also expires the queued
    thoughts and rotates the session.
    """

    def __init__(
        self,
        bus: EventBus,
        session: ReflectionSession,
        tools: ReflectionTools,
        log: RoomLog,
        routing: TaskRouting,
        thoughts: ThoughtQueue,
        lines: Sequence[Callable[[float], Awaitable[list[str]]]] = (),
    ):
        self._bus = bus
        self._session = session
        self._tools = tools
        self._log = log
        self._routing = routing
        self._thoughts = thoughts
        self._lines = list(lines)
        self._conversation_id = ""
        self._as_of_turn_id = ""
        self._notes: list[str] = []
        self._dirty = False
        self._pass: asyncio.Task[None] | None = None
        self._subscription: Subscription | None = None
        self._runner: asyncio.Task[None] | None = None

    def start(self):
        """Subscribes to the bus and starts reading events."""
        self._subscription = self._bus.subscribe(
            ExchangeRecorded,
            WorkerEvent,
            WorkerNotice,
            SessionFinished,
            ThoughtResolved,
            TurnRecorded,
            ConversationEnded,
            SystemStatusChanged,
        )
        self._runner = asyncio.create_task(self._run(self._subscription))

    async def close(self):
        """Stops reading events, cancels the pass in flight and closes the session."""
        subscription, self._subscription = self._subscription, None
        if subscription is not None:
            subscription.close()
        runner, self._runner = self._runner, None
        if runner is not None:
            await asyncio.gather(runner, return_exceptions=True)
        await self._cancel()
        await self._session.close()

    def set_conversation(self, conversation_id: str):
        """Sets the conversation whose events the loop reads."""
        self._conversation_id = conversation_id

    @property
    def notes(self) -> list[str]:
        """Returns the gathered lines the next pass sends ahead of the room lines."""
        return list(self._notes)

    async def _run(self, subscription: Subscription):
        async for event in subscription:
            try:
                await self._handle(event)
            except Exception:
                logger.exception("Reflection could not handle {}", type(event).__name__)

    async def _handle(self, event):
        match event:
            case ExchangeRecorded():
                self._conversation_id = event.conversation_id
                self._log.append(event.lines)
                self._trigger()
            case WorkerEvent():
                if not self._conversation_id:
                    if _ends_system_two_task(event, self._routing.subscribed):
                        logger.info(
                            "Reflection drops the result of {}: its conversation ended",
                            event.task_id,
                        )
                    return
                if self._routing.consume(event):
                    self._trigger()
            case SessionFinished():
                if not self._conversation_id:
                    return
                self._log.append(
                    [
                        RENDERER.render(
                            [SignalLine(tag="Session", label=event.name, text=event.text)]
                        )
                    ]
                )
                self._trigger()
            case WorkerNotice():
                if not self._routing.notice(event):
                    return
                if not self._conversation_id:
                    if event.kind != "question":
                        return
                    self._conversation_id = self._routing.conversation(event.task_id)
                self._trigger()
            case ThoughtResolved():
                thought = await self._thoughts.resolve(
                    event.thought_id, event.fate, event.turn_id
                )
                if thought is not None:
                    text = (
                        f'your {thought.level} thought {thought.thought_id}, "{thought.text}": '
                        f"{FATES[event.fate]}."
                    )
                    self._notes.append(_line("Reflection", text))
            case TurnRecorded():
                self._follow(event.record)
            case ConversationEnded():
                await self._cancel()
                await self._thoughts.expire(event.conversation_id)
                await self._session.rotate()
                self._log.clear()
                self._routing.clear()
                self._notes.clear()
                self._conversation_id = self._as_of_turn_id = ""
            case SystemStatusChanged() if event.status.status == "usage_paused":
                await self._cancel()

    def _follow(self, record: TurnRecord):
        """Tracks the conversation's latest assistant turn and notes a cut-off answer."""
        if record.speaker == "assistant" and record.conversation_id == self._conversation_id:
            self._as_of_turn_id = record.turn_id
        if record.speaker == "assistant" and record.was_interrupted:
            clause = record.interrupted_clause_text or record.text
            self._notes.append(_line("Said aloud", f"The answer was cut off at: {clause}"))

    def _trigger(self):
        if self._pass is not None and not self._pass.done():
            self._dirty = True
        else:
            self._pass = asyncio.create_task(self._passes())

    async def _passes(self):
        while True:
            self._dirty = False
            try:
                await self._run_pass()
            except Exception:
                logger.exception("Reflection pass failed")
            if not self._dirty:
                return

    async def _run_pass(self):
        pending, notes = self._log.pending(), list(self._notes)
        if not pending:
            return
        started = time.monotonic()
        now = time.time()
        extra = [line for source in self._lines for line in await source(now)]
        message = "\n".join([*self._routing.tally(now), *extra, *notes, *pending])
        self._tools.begin(self._conversation_id, self._as_of_turn_id)
        try:
            await self._session.think(message)
        except UsagePausedError:
            logger.info("Reflection pass waits: usage paused")
            return
        except ConnectionTroubleError as error:
            logger.warning("Reflection pass lost its connection: {}", error)
            return
        finally:
            self._note_passed()
        self._log.advance(len(pending))
        del self._notes[: len(notes)]
        logger.info(
            "Reflection pass over {} lines took {:.1f} s and passed {} thoughts",
            len(pending),
            time.monotonic() - started,
            len(self._tools.passed),
        )

    def _note_passed(self):
        """Notes the thoughts the pass passed into the session history."""
        for thought in self._tools.passed:
            grounds = "" if thought.grounds is None else f" (grounds: {thought.grounds})"
            self._session.note(
                _line(
                    "Reflection",
                    f"you passed {thought.level} thought {thought.thought_id}: "
                    f"{thought.text}{grounds}",
                )
            )

    async def _cancel(self):
        task, self._pass = self._pass, None
        self._dirty = False
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _line(tag, text: str) -> str:
    return RENDERER.render([SignalLine(tag=tag, label=None, text=text)])


def _ends_system_two_task(event: WorkerEvent, subscribed: list[str]) -> bool:
    """Returns whether `event` is the result of a task System 2 started or subscribed to."""
    return event.status in ENDED and (
        event.started_by == "reflection" or event.task_id in subscribed
    )
