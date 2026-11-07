import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from jarvis.contracts import BridgePort, ResponderPort, SpeechOutputPort
from jarvis.turns.turn_state_machine import TurnStateMachine


class ReplyRunner:
    """The reply in progress: one task at a time speaks for the controller.

    A started reply becomes the current one before its first step runs, under any task factory
    of the loop. A reply that finishes while current returns the state to `idle`. A cut drops
    the current reply, stops playback, interrupts the responder and cancels the bridge. Time
    comes from `now`.
    """

    def __init__(
        self,
        machine: TurnStateMachine,
        speech_out: SpeechOutputPort,
        responder: ResponderPort,
        bridge: BridgePort | None,
        now: Callable[[], float],
    ):
        self._machine = machine
        self._speech_out = speech_out
        self._responder = responder
        self._bridge = bridge
        self._now = now
        self._task: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self, coroutine: Coroutine[Any, Any, None]):
        """Runs `coroutine` as the current reply."""
        task = asyncio.Task(coroutine, eager_start=False)
        self._task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def is_current(self, task: asyncio.Task[None] | None) -> bool:
        """Returns whether `task` is the current reply."""
        return self._task is task

    def finish(self, task: asyncio.Task[None] | None):
        """Ends `task`'s reply and enters `idle` when it is the current one."""
        if self._task is task:
            self._task = None
            self._machine.enter("idle", self._now())

    async def cut(self):
        """Drops the current reply and silences it."""
        self._task = None
        self._speech_out.stop()
        await self._responder.interrupt()
        if self._bridge is not None:
            await self._bridge.cancel()
