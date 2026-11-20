import asyncio
import time
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.listen_config import ListenConfig
from jarvis.contracts import (
    ListeningChanged,
    ListenReason,
    NameHeard,
    TurnRecorded,
    TurnState,
    TurnStateChanged,
    WorkerViewChanged,
)
from jarvis.contracts.literals import SPEAKING_STATES as REPLYING
from jarvis.contracts.records.turn_record import TurnRecord

IDLE: ListenReason = "idle"
OWNER: ListenReason = "owner"
NAME: ListenReason = "name"
USER_TURN: tuple[TurnState, ...] = ("user_speaking", "user_paused", "user_thinking")
TICK_S = 0.1
POLL_S = 1.0


class Listening:
    """The one listening gate of the microphone.

    The gate is open at the start. It closes `idle_s` seconds after the last user turn's end, at
    the owner's M key, or at the end of a reply acknowledging a requested mute (the assistant turn
    of a spoken reply, the return to `idle` of a silent one). It opens at the owner's name or at
    the M key, and an opening clears a requested mute. The idle deadline that falls while an
    utterance is open waits for the reply's assistant `TurnRecorded`; the deadline that falls
    while the owner speaks waits for his turn to end. A name hit and an owner unmute restart the
    idle deadline at that moment. `woken_by_name` holds from a name that opens the closed gate
    until the next assistant turn or the next change of the gate. Every change publishes
    `ListeningChanged`, logs its reason at INFO and calls `set_user_muted`; a close calls
    `drop_utterance`. While a worker view is open the idle deadline waits; opening a view reopens
    a gate the idle deadline closed, and closing it restarts the deadline. An owner's mute stays.
    Time comes from `now` and waits from `sleep`.
    """

    def __init__(
        self,
        config: ListenConfig,
        bus: EventBus,
        playing: Callable[[], bool],
        set_user_muted: Callable[[bool], None],
        drop_utterance: Callable[[], None],
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._idle_s = config.idle_s
        self._bus = bus
        self._playing = playing
        self._set_user_muted = set_user_muted
        self._drop_utterance = drop_utterance
        self._now = now
        self._sleep = sleep
        self._muted = False
        self._last_user_ts = now()
        self._armed: ListenReason | None = None
        self._deferred = False
        self._in_user_turn = False
        self._woken = False
        self._reason: ListenReason | None = None
        self._worker_open = False

    @property
    def muted(self) -> bool:
        """Returns whether the gate is closed."""
        return self._muted

    @property
    def woken_by_name(self) -> bool:
        """Returns whether the name opened the closed gate and no assistant turn has ended since."""
        return self._woken

    def request_mute(self, reason: ListenReason):
        """Arms a mute that closes when the current reply ends, after any speech that plays."""
        if not self._muted:
            self._armed = reason

    def set_owner_muted(self, muted: bool):
        """Closes or opens the gate at the owner's key and restarts the deadline on opening."""
        if muted:
            self._apply(True, OWNER)
            return
        self._armed = None
        self._last_user_ts = self._now()
        self._deferred = False
        self._apply(False, OWNER)

    def name_heard(self):
        """Opens the gate at the owner's name, restarts the deadline and clears the armed mute."""
        self._armed = None
        self._last_user_ts = self._now()
        self._deferred = False
        woken = self._muted or self._woken
        self._apply(False, NAME)
        self._woken = woken

    def on_turn(self, record: TurnRecord):
        """Moves the deadline on a user turn and applies a pending close on an assistant turn."""
        if record.speaker == "user":
            self._last_user_ts = max(self._last_user_ts, record.t_end)
            self._deferred = False
            return
        self._woken = False
        if self._armed is not None:
            self._close_armed()
        elif self._deferred:
            self._deferred = False
            self._close(IDLE)

    def worker_view(self, open_: bool):
        """Follows the worker view: an open view reopens an idle-closed gate and holds the deadline.

        A view that closes restarts the idle deadline.
        """
        self._worker_open = open_
        if not open_:
            self._last_user_ts = self._now()
            return
        if self._muted and self._reason == IDLE:
            self._last_user_ts = self._now()
            self._apply(False, OWNER)

    async def run(self):
        """Follows turns and the name, and closes the gate at the idle deadline."""
        subscription = self._bus.subscribe(
            TurnRecorded, NameHeard, TurnStateChanged, WorkerViewChanged
        )
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self._follow(subscription))
                group.create_task(self._watch())
        finally:
            subscription.close()

    async def _follow(self, subscription: Subscription):
        async for event in subscription:
            match event:
                case TurnRecorded(record=record):
                    self.on_turn(record)
                case NameHeard():
                    self.name_heard()
                case WorkerViewChanged(task_id=task_id):
                    self.worker_view(task_id is not None)
                case TurnStateChanged(old=old, new=new):
                    self._in_user_turn = new in USER_TURN
                    if old in REPLYING and new == "idle" and self._armed is not None:
                        self._close_armed()

    async def _watch(self):
        while True:
            if self._muted:
                await self._sleep(POLL_S)
                continue
            if self._in_user_turn or self._worker_open:
                await self._sleep(TICK_S)
                continue
            remaining = self._last_user_ts + self._idle_s - self._now()
            if remaining > 0:
                await self._sleep(remaining)
                continue
            self._idle()
            await self._sleep(TICK_S)

    def _close_armed(self):
        reason, self._armed = self._armed, None
        self._deferred = False
        self._close(reason)

    def _idle(self):
        if self._playing():
            self._deferred = True
            return
        self._close(IDLE)

    def _close(self, reason: ListenReason):
        if self._muted:
            return
        self._apply(True, reason)

    def _apply(self, muted: bool, reason: ListenReason):
        if muted == self._muted:
            return
        self._muted = muted
        self._reason = reason
        self._woken = False
        logger.info("Listening {} by {}", "muted" if muted else "unmuted", reason)
        self._set_user_muted(muted)
        if muted:
            self._drop_utterance()
        self._bus.publish(ListeningChanged(ts=self._now(), muted=muted, reason=reason))
