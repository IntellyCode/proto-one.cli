import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from loguru import logger

from jarvis.contracts import ResponderPort, SpeechOutputPort
from jarvis.turns.spoken_reply import SpokenReply
from jarvis.turns.turn_state_machine import TurnStateMachine


class ReplyRunner:
    """The reply in progress: one task at a time speaks for the controller.

    A started reply becomes the current one before its first step runs, under any task factory of
    the loop. A reply that finishes while current returns the state to `idle`. `stop` drops the
    current reply and stops playback, then has the responder stop its reply at the playback cut
    and rewind its session. A step that raises is logged at WARNING. The current reply attaches its
    `SpokenReply`; `streaming` reads whether the current reply's stream is open. Time comes from
    `now`.
    """

    def __init__(
        self,
        machine: TurnStateMachine,
        speech_out: SpeechOutputPort,
        responder: ResponderPort,
        now: Callable[[], float],
    ):
        self._machine = machine
        self._speech_out = speech_out
        self._responder = responder
        self._now = now
        self._task: asyncio.Task[None] | None = None
        self._reply: SpokenReply | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self, coroutine: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        """Runs `coroutine` as the current reply and returns its task."""
        task = asyncio.Task(coroutine, eager_start=False)
        self._task = task
        self._reply = None
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    @property
    def streaming(self) -> bool:
        """Whether a current reply exists whose stream is open or about to open."""
        if self._task is None:
            return False
        return self._reply is None or self._reply.streaming

    def is_current(self, task: asyncio.Task[None] | None) -> bool:
        """Returns whether `task` is the current reply."""
        return self._task is task

    def attach(self, task: asyncio.Task[None] | None, reply: SpokenReply):
        """Makes `reply` the current reply's speech when `task` is the current one."""
        if self._task is task:
            self._reply = reply

    def finish(self, task: asyncio.Task[None] | None):
        """Ends `task`'s reply and enters `idle` when it is the current one."""
        if self._task is task:
            self._task = None
            self._reply = None
            self._machine.enter("idle", self._now())

    async def stop(self):
        """Drops the current reply, silences it and stops the responder's reply at the cut."""
        self._task = None
        self._reply = None
        cut = self._speech_out.stop()
        try:
            await self._responder.stop(cut)
        except Exception as error:
            logger.warning("Responder stop failed: {}", error)
