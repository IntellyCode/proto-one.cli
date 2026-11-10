import asyncio
import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.app.shutdown import Shutdown
from jarvis.bus import EventBus
from jarvis.contracts import SystemName, SystemPhase, SystemStatus, SystemStatusChanged

GATE = frozenset({"mind", "voice"})

Outcome = SystemPhase | tuple[SystemPhase, str] | None
Step = Callable[[], Awaitable[Outcome] | Outcome]
Close = Callable[[], Awaitable[Any] | Any]


class Startup:
    """Runs the registered load steps together, reports each system's phase, then opens input.

    `register` adds a load step and `register_open` an open step, each under its system's name
    with an optional close step; registering publishes `waiting`, and `declare` publishes
    `waiting` for systems whose steps register later. `run()` starts the load steps
    registered since the last run together, in registration order: each publishes `loading`,
    hands the system's close step to `shutdown`, awaits its step and publishes the phase it
    returns, `ready` when it returns None, with the time it took; a step that returns a phase and
    a detail publishes both. A step that raises publishes
    `failed` with the error; every step runs to its end, then the first error propagates. A step
    that depends on another is registered for a later run. Once every system of `GATE`, the mind
    and the voice, has reported a phase, the open steps run once, one after another. `systems`
    holds the latest status published for each system.
    """

    def __init__(self, bus: EventBus, shutdown: Shutdown):
        self._bus = bus
        self._shutdown = shutdown
        self.systems: dict[SystemName, SystemStatus] = {}
        self._loads: list[tuple[SystemName, Step, Close | None]] = []
        self._opens: list[tuple[SystemName, Step, Close | None]] = []
        self._reported: set[SystemName] = set()

    def declare(self, *systems: SystemName):
        """Publishes `waiting` for each of `systems`, every system the run will start."""
        for system in systems:
            self._publish(system, "waiting", None, None)

    def register(self, system: SystemName, step: Step, close: Close | None = None):
        """Adds the load step of `system`, with the close step shutdown runs once it began."""
        self._loads.append((system, step, close))
        self._publish(system, "waiting", None, None)

    def register_open(self, system: SystemName, step: Step, close: Close | None = None):
        """Adds a step that runs once the mind and the voice have reported."""
        self._opens.append((system, step, close))
        self._publish(system, "waiting", None, None)

    async def run(self):
        """Runs the pending load steps, then the open steps once the gate's systems reported."""
        loads, self._loads = self._loads, []
        results = await asyncio.gather(
            *(self._run(system, step, close) for system, step, close in loads),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result
        if GATE <= self._reported:
            opens, self._opens = self._opens, []
            for system, step, close in opens:
                await self._run(system, step, close)

    async def _run(self, system: SystemName, step: Step, close: Close | None):
        self._publish(system, "loading", None, None)
        if close is not None:
            self._shutdown.register(system, close)
        started = time.monotonic()
        try:
            result = step()
            outcome = (await result if inspect.isawaitable(result) else result) or "ready"
        except Exception as error:
            self._publish(system, "failed", str(error), time.monotonic() - started)
            raise
        phase, detail = outcome if isinstance(outcome, tuple) else (outcome, None)
        self._reported.add(system)
        self._publish(system, phase, detail, time.monotonic() - started)

    def _publish(
        self, system: SystemName, phase: SystemPhase, detail: str | None, took_s: float | None
    ):
        if took_s is not None:
            logger.info("System {} {} in {:.2f} s", system, phase, took_s)
        status = SystemStatus(system=system, status=phase, detail=detail, took_s=took_s)
        self.systems[system] = status
        self._bus.publish(SystemStatusChanged(ts=time.time(), status=status))
