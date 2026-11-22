import asyncio
import json
import math
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from datetime import time as clock
from typing import Any

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.sleep_config import SleepConfig
from jarvis.contracts import ConversationEnded, HeartbeatTicked, TurnRecorded, WorkerEvent
from jarvis.memory.kv_store import KvStore
from jarvis.sleep.maintenance_jobs import MaintenanceJobs, attempt

LONG_KEY = "maintenance.last_long_ts"
DAILY_KEY = "maintenance.last_daily_date"
WEEKLY_KEY = "maintenance.last_weekly_ts"
PROGRESS_KEYS = {"daily": "maintenance.daily_progress", "weekly": "maintenance.weekly_progress"}
POLL_S = 60.0
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class MaintenanceRunner:
    """The one maintenance scheduler: runs the jobs of five tiers, one job at a time.

    Each `step()` runs the first due tier in priority order, its jobs in list order:

    - end: each `end` job, in list order, over the conversations its paired query returns; due
      at the first step and after each `ConversationEnded`.
    - light: due `light_every_min` after the previous light run (or the start) while work waits,
      and `light_after_worker_s` after a `WorkerEvent(done)` with sources. Work waits from the
      start, after a `HeartbeatTicked` with a gist draft, after such a worker event, and after a
      voice user turn.
    - long: due `long_every_min` after the later of the previous long run and the start, and at
      once when the previous long run is older than `long_stale_h` at the start or absent.
    - daily: due once the local time passes `daily_at` on a date later than the previous daily
      run's date.
    - weekly: due once the local time passes `weekly_at` (`Ddd HH:MM`) after the previous weekly
      run.

    A job that raises is logged and the tier goes on with its next job. The long, daily and
    weekly tiers stamp their run in `kv` under `LONG_KEY`, `DAILY_KEY` and `WEEKLY_KEY` once their
    jobs return. The daily and weekly tiers record the name of each job they finish within their
    slot under `PROGRESS_KEYS`, so a tier that starts again within the same slot, after a restart
    or a reload cut it, runs only the jobs still missing. `covered_day()` is the day the daily
    tier covers: the day before its slot's date.

    `at_shutdown` runs the daily and weekly tiers whose next slot falls within
    `shutdown_ahead_h` hours and is still unstamped, after `announce` received the cap, all
    within `shutdown_cap_s` seconds. The daily tier at shutdown starts only when
    `MaintenanceJobs.day_stale` reports the covered day's summary as awaiting a build. It runs
    without the jobs in `MaintenanceJobs.worker_jobs` and leaves the jobs in
    `MaintenanceJobs.day_jobs` unrecorded;
    it leaves its stamp unset, so the next start or slot runs the missing and the unrecorded
    jobs. The weekly tier is stamped with its slot. A tier that reaches the cap stops its running
    job and logs the jobs left; a cancelled shutdown keeps the tier's finished jobs. While
    `ready` returns False, `step` and `at_shutdown` run and stamp nothing, and `step` returns
    `POLL_S`. Local time is the system's.
    """

    def __init__(
        self,
        config: SleepConfig,
        bus: EventBus,
        kv: KvStore,
        jobs: MaintenanceJobs,
        now: Callable[[], float],
        weekly_at: str,
        ready: Callable[[], bool],
    ) -> None:
        self._config = config
        self._bus = bus
        self._kv = kv
        self._jobs = jobs
        self._now = now
        self._ready = ready
        day, at = weekly_at.split()
        self._weekly_day = DAYS.index(day)
        self._weekly_at = clock.fromisoformat(at)
        self._daily_at = clock.fromisoformat(config.daily_at)
        self._started = now()
        self._covered: date | None = None
        self._end_pending = True
        self._light_pending = True
        self._light_at = self._started + config.light_every_min * 60.0
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()

    async def run(self) -> None:
        """Follows the bus and runs due tiers until cancelled."""
        subscription = self._bus.subscribe(
            ConversationEnded, WorkerEvent, HeartbeatTicked, TurnRecorded
        )
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self._follow(subscription))
                group.create_task(self._schedule())
        finally:
            subscription.close()

    async def step(self) -> float:
        """Runs the first due tier, or none.

        Returns:
            0 after a tier ran, or `POLL_S` while usage is unavailable, or the seconds until the
            next tier falls due, at most `POLL_S`.
        """
        async with self._lock:
            if not self._ready():
                return POLL_S
            now = self._now()
            if self._end_pending:
                self._end_pending = False
                await self._jobs.drain_end()
                return 0.0
            if self._light_pending and now >= self._light_at:
                self._light_pending = False
                await self._tier("light", self._jobs.light)
                self._light_at = self._now() + self._config.light_every_min * 60.0
                return 0.0
            long_at = await self._long_at()
            if now >= long_at:
                await self._tier("long", self._jobs.long)
                await self._kv.set(LONG_KEY, str(self._now()))
                return 0.0
            local = datetime.fromtimestamp(now)
            daily_at = datetime.combine(local.date(), self._daily_at)
            last_daily = await self._kv.get(DAILY_KEY)
            if local >= daily_at and (
                last_daily is None or date.fromisoformat(last_daily) < local.date()
            ):
                self._covered = local.date() - timedelta(days=1)
                await self._tier("daily", self._jobs.daily, local.date().isoformat())
                await self._kv.set(DAILY_KEY, local.date().isoformat())
                return 0.0
            weekly_at = self._last_weekly_at(local)
            if float(await self._kv.get(WEEKLY_KEY) or -math.inf) < weekly_at.timestamp():
                await self._tier("weekly", self._jobs.weekly, str(weekly_at.timestamp()))
                await self._kv.set(WEEKLY_KEY, str(self._now()))
                return 0.0
            next_daily = daily_at if local < daily_at else daily_at + timedelta(days=1)
            due = [
                long_at,
                next_daily.timestamp(),
                (weekly_at + timedelta(days=7)).timestamp(),
            ]
            if self._light_pending:
                due.append(self._light_at)
            return max(0.0, min(POLL_S, min(due) - now))

    async def drain_end(self) -> None:
        """Runs each end job over the conversations its paired query returns."""
        async with self._lock:
            await self._jobs.drain_end()

    async def at_shutdown(self, announce: Callable[[float], None]) -> None:
        """Runs the daily and weekly tiers whose next slot falls within `shutdown_ahead_h` hours.

        Args:
            announce: Receives `shutdown_cap_s` once, before the first due tier starts.
        """
        async with self._lock:
            if not self._ready():
                return
            now = self._now()
            local = datetime.fromtimestamp(now)
            ahead_s = self._config.shutdown_ahead_h * 3600.0
            due: list[tuple[str, datetime, str, str]] = []
            daily_slot = datetime.combine(local.date(), self._daily_at)
            if daily_slot <= local:
                daily_slot += timedelta(days=1)
            last_daily = await self._kv.get(DAILY_KEY)
            covered = daily_slot.date() - timedelta(days=1)
            if (
                daily_slot.timestamp() - now <= ahead_s
                and (last_daily is None or date.fromisoformat(last_daily) < daily_slot.date())
                and (self._jobs.day_stale is None or await self._jobs.day_stale(covered))
            ):
                slot = daily_slot.date().isoformat()
                due.append(("daily", daily_slot, slot, slot))
            weekly_slot = self._last_weekly_at(local) + timedelta(days=7)
            last_weekly = float(await self._kv.get(WEEKLY_KEY) or -math.inf)
            if weekly_slot.timestamp() - now <= ahead_s and last_weekly < weekly_slot.timestamp():
                stamp = str(weekly_slot.timestamp())
                due.append(("weekly", weekly_slot, stamp, stamp))
            if not due:
                return
            cap = self._config.shutdown_cap_s
            announce(cap)
            deadline = asyncio.get_running_loop().time() + cap
            for name, slot_at, slot, stamp in due:
                if name == "daily":
                    self._covered = slot_at.date() - timedelta(days=1)
                if name == "daily":
                    left = await self._tier(
                        name,
                        self._jobs.daily,
                        slot,
                        deadline,
                        skip=self._jobs.worker_jobs,
                        unrecorded=self._jobs.day_jobs,
                    )
                else:
                    left = await self._tier(name, self._jobs.weekly, slot, deadline)
                    await self._kv.set(WEEKLY_KEY, stamp)
                if left:
                    logger.info(
                        "Maintenance {} tier at shutdown reached {} s; left for the next run: {}",
                        name,
                        cap,
                        ", ".join(left),
                    )
                    return

    def covered_day(self) -> date:
        """Returns the day the daily tier covers: the day before its slot's date."""
        if self._covered is not None:
            return self._covered
        return datetime.fromtimestamp(self._now()).date() - timedelta(days=1)

    async def _tier(
        self,
        name: str,
        jobs: dict[str, Callable[[], Awaitable[Any]]],
        slot: str | None = None,
        deadline: float | None = None,
        skip: frozenset[str] = frozenset(),
        unrecorded: frozenset[str] = frozenset(),
    ) -> list[str]:
        """Runs the jobs of tier `name` still missing in `slot`, until `deadline`.

        Jobs named in `skip` stay unrun and jobs named in `unrecorded` run without entering the
        slot's progress record.

        Returns:
            The names of the jobs left when `deadline` passed, empty when every job ran.
        """
        logger.info("Maintenance {} tier starts", name)
        done = await self._done(name, slot)
        for key, job in jobs.items():
            if key in done or key in skip:
                continue
            label = f"Maintenance {name} job {key}"
            if deadline is None:
                await attempt(label, job())
            else:
                remaining = deadline - asyncio.get_running_loop().time()
                try:
                    async with asyncio.timeout(max(0.0, remaining)):
                        await attempt(label, job())
                except TimeoutError:
                    return [k for k in jobs if k not in done and k not in skip]
            if slot is not None and key not in unrecorded:
                done.add(key)
                await self._kv.set(
                    PROGRESS_KEYS[name], json.dumps({"slot": slot, "done": sorted(done)})
                )
        return []

    async def _done(self, name: str, slot: str | None) -> set[str]:
        """Returns the names of the jobs of tier `name` already finished within `slot`."""
        if slot is None:
            return set()
        stored = await self._kv.get(PROGRESS_KEYS[name])
        if stored is None:
            return set()
        progress = json.loads(stored)
        return set(progress["done"]) if progress["slot"] == slot else set()

    async def _long_at(self) -> float:
        last = await self._kv.get(LONG_KEY)
        if last is None or self._started - float(last) > self._config.long_stale_h * 3600.0:
            return -math.inf
        return max(float(last), self._started) + self._config.long_every_min * 60.0

    def _last_weekly_at(self, local: datetime) -> datetime:
        days_back = (local.weekday() - self._weekly_day) % 7
        weekly_at = datetime.combine(local.date() - timedelta(days=days_back), self._weekly_at)
        return weekly_at - timedelta(days=7) if weekly_at > local else weekly_at

    async def _schedule(self) -> None:
        while True:
            self._wake.clear()
            delay = await self.step()
            if delay > 0:
                try:
                    await asyncio.wait_for(self._wake.wait(), delay)
                except TimeoutError:
                    pass

    async def _follow(self, subscription: Subscription) -> None:
        async for event in subscription:
            match event:
                case ConversationEnded():
                    self._end_pending = True
                case WorkerEvent(status="done" | "waiting", sources=[_, *_]):
                    self._light_pending = True
                    self._light_at = min(
                        self._light_at, self._now() + self._config.light_after_worker_s
                    )
                case HeartbeatTicked(record=record) if record.gist is not None:
                    self._light_pending = True
                case TurnRecorded(record=record) if (record.speaker, record.channel) == (
                    "user",
                    "voice",
                ):
                    self._light_pending = True
                case _:
                    continue
            self._wake.set()
