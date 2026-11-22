import asyncio
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.bus import EventBus
from jarvis.config.sleep_config import SleepConfig
from jarvis.contracts import WorkerEvent
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore
from jarvis.sleep.maintenance_jobs import MaintenanceJobs
from jarvis.sleep.maintenance_runner import (
    DAILY_KEY,
    LONG_KEY,
    POLL_S,
    WEEKLY_KEY,
    MaintenanceRunner,
)

WEDNESDAY_NOON = datetime(2026, 11, 4, 12, 0)
MIN = 60.0


class Clock:
    """A settable wall clock: `t` is the time it returns."""

    def __init__(self, local: datetime):
        self.t = local.timestamp()

    def __call__(self) -> float:
        """Returns `t`."""
        return self.t


class Jobs:
    """Records every job call in `calls`; a job named in `failing` raises.

    A job named in `blocking` waits until it is cancelled. `daily` names the daily jobs.

    The `ingest` and `capture` end jobs stamp their conversation as the real passes do.
    """

    def __init__(self, conversations: ConversationStore):
        self.calls: list[str] = []
        self.failing: set[str] = set()
        self.blocking: set[str] = set()
        self.daily = ["daily"]
        self.workers: set[str] = set()
        self.day: set[str] = set()
        self._conversations = conversations

    def job(self, name: str, stamp=None):
        """Returns a job that records `name` and its arguments, then runs `stamp` on them."""

        async def run(*args: str):
            self.calls.append(" ".join([name, *args]))
            if name in self.failing:
                raise RuntimeError(name)
            if name in self.blocking:
                await asyncio.Event().wait()
            if stamp is not None:
                await stamp(*args)

        run.__qualname__ = name
        return run

    def tiers(self) -> MaintenanceJobs:
        """Returns two end, two light and one job of each other tier."""
        conversations = self._conversations
        return MaintenanceJobs(
            end=[
                (conversations.pending_ingest, self.job("ingest", conversations.mark_ingested)),
                (conversations.pending_capture, self.job("capture", conversations.mark_captured)),
            ],
            light={"gists": self.job("gists"), "curate": self.job("curate")},
            long={"long": self.job("long")},
            daily={name: self.job(name) for name in self.daily},
            weekly={"weekly": self.job("weekly")},
            worker_jobs=frozenset(self.workers),
            day_jobs=frozenset(self.day),
        )


@pytest.fixture
async def database(tmp_path: Path):
    database = Database()
    await database.open(tmp_path / "jarvis.db")
    yield database
    await database.close()


@pytest.fixture
def sleep_config(config) -> SleepConfig:
    return config.sleep


async def build(
    database: Database,
    config: SleepConfig,
    local: datetime = WEDNESDAY_NOON,
    fresh: bool = True,
    long_age_s: float = 0.0,
) -> SimpleNamespace:
    clock = Clock(local)
    kv = KvStore(database)
    if fresh:
        await kv.set(LONG_KEY, str(clock.t - long_age_s))
        await kv.set(DAILY_KEY, local.date().isoformat())
        await kv.set(WEEKLY_KEY, str(clock.t))
    bus = EventBus(asyncio.get_running_loop())
    conversations = ConversationStore(database)
    jobs = Jobs(conversations)
    ready = [True]
    runner = MaintenanceRunner(
        config, bus, kv, jobs.tiers(), clock, "Sun 05:00", lambda: ready[0]
    )
    return SimpleNamespace(
        runner=runner,
        clock=clock,
        kv=kv,
        jobs=jobs,
        bus=bus,
        conversations=conversations,
        ready=ready,
    )


async def drain(runner: MaintenanceRunner) -> float:
    while (delay := await runner.step()) == 0.0:
        pass
    return delay


async def until(condition, timeout: float = 2.0) -> None:
    """Waits for `condition` to hold, checking every millisecond, and asserts before `timeout`."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.001)


async def ended(conversations: ConversationStore, conversation_id: str, started_ts: float):
    await conversations.open(conversation_id, started_ts)
    await conversations.close(conversation_id, started_ts + 60.0, 2)


async def test_end_jobs_run_first_for_every_pending_conversation(database, sleep_config):
    parts = await build(database, sleep_config)
    await ended(parts.conversations, "C-2", 2_000.0)
    await ended(parts.conversations, "C-1", 1_000.0)
    await parts.conversations.mark_ingested("C-2")
    parts.clock.t += 10 * MIN
    await drain(parts.runner)
    assert parts.jobs.calls == ["ingest C-1", "capture C-1", "capture C-2", "gists", "curate"]


async def test_conversation_pending_only_capture_is_captured_once_and_never_ingested(
    database, sleep_config
):
    parts = await build(database, sleep_config)
    await ended(parts.conversations, "C-1", 1_000.0)
    await parts.conversations.mark_ingested("C-1")
    await parts.runner.drain_end()
    await parts.runner.drain_end()
    await drain(parts.runner)
    assert parts.jobs.calls == ["capture C-1"]


async def test_light_job_fires_after_5_minutes_with_pending_work(database, sleep_config):
    parts = await build(database, sleep_config)
    await drain(parts.runner)
    parts.clock.t += 5 * MIN - 1
    assert await drain(parts.runner) == pytest.approx(1.0)
    assert parts.jobs.calls == []
    parts.clock.t += 1
    await drain(parts.runner)
    assert parts.jobs.calls == ["gists", "curate"]
    parts.clock.t += 10 * MIN
    await drain(parts.runner)
    assert parts.jobs.calls == ["gists", "curate"]


async def test_finished_worker_task_brings_the_light_job_to_60_seconds(database, sleep_config):
    parts = await build(database, sleep_config)
    await drain(parts.runner)
    parts.clock.t += 6 * MIN
    await drain(parts.runner)
    parts.jobs.calls.clear()
    run = asyncio.create_task(parts.runner.run())
    await drain(parts.runner)
    parts.bus.publish(worker_done())
    await until(
        lambda: parts.runner._light_at - parts.clock.t
        == pytest.approx(sleep_config.light_after_worker_s)
    )
    parts.clock.t += 59
    await parts.runner.step()
    assert parts.jobs.calls == []
    parts.clock.t += 1
    await drain(parts.runner)
    assert parts.jobs.calls == ["gists", "curate"]
    run.cancel()
    await asyncio.wait([run])


async def test_a_waiting_round_brings_the_light_job_to_60_seconds(database, sleep_config):
    parts = await build(database, sleep_config)
    await drain(parts.runner)
    run = asyncio.create_task(parts.runner.run())
    await drain(parts.runner)
    parts.bus.publish(worker_done("waiting"))
    await until(
        lambda: parts.runner._light_at - parts.clock.t
        == pytest.approx(sleep_config.light_after_worker_s)
    )
    run.cancel()
    await asyncio.wait([run])


async def test_long_job_runs_90_minutes_after_the_last(database, sleep_config):
    parts = await build(database, sleep_config)
    parts.clock.t += 89 * MIN
    await drain(parts.runner)
    assert "long" not in parts.jobs.calls
    parts.clock.t += 1 * MIN
    await drain(parts.runner)
    assert parts.jobs.calls.count("long") == 1
    assert float(await parts.kv.get(LONG_KEY)) == parts.clock.t


async def test_long_job_runs_at_start_when_the_last_is_over_2_hours_old(database, sleep_config):
    parts = await build(database, sleep_config, long_age_s=3 * 3600)
    await drain(parts.runner)
    assert parts.jobs.calls == ["long"]


async def test_daily_job_runs_at_0330_local(database, sleep_config):
    parts = await build(database, sleep_config, datetime(2026, 11, 5, 3, 29))
    await parts.kv.set(DAILY_KEY, "2026-11-04")
    await drain(parts.runner)
    assert "daily" not in parts.jobs.calls
    parts.clock.t += 1 * MIN
    await drain(parts.runner)
    assert parts.jobs.calls.count("daily") == 1
    assert await parts.kv.get(DAILY_KEY) == "2026-11-05"


async def test_weekly_job_runs_on_sunday_at_0500(database, sleep_config):
    parts = await build(database, sleep_config, datetime(2026, 11, 8, 4, 59))
    await parts.kv.set(WEEKLY_KEY, str(datetime(2026, 11, 1, 5, 1).timestamp()))
    await drain(parts.runner)
    assert "weekly" not in parts.jobs.calls
    parts.clock.t += 1 * MIN
    await drain(parts.runner)
    assert parts.jobs.calls.count("weekly") == 1
    parts.clock.t += 3 * 86_400
    await parts.kv.set(DAILY_KEY, "2026-11-11")
    await parts.kv.set(LONG_KEY, str(parts.clock.t))
    await drain(parts.runner)
    assert parts.jobs.calls.count("weekly") == 1


async def test_failing_job_leaves_the_next_job_running(database, sleep_config):
    parts = await build(database, sleep_config)
    parts.jobs.failing.add("gists")
    parts.clock.t += 5 * MIN
    await drain(parts.runner)
    assert parts.jobs.calls == ["gists", "curate"]


async def test_two_jobs_never_run_at_once(database, sleep_config):
    parts = await build(database, sleep_config, fresh=False)
    running = 0
    peak = 0

    async def slow(*args: str):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1

    end = [(parts.conversations.pending_ingest, slow)]
    tiers = MaintenanceJobs(
        end=end,
        light={"slow": slow},
        long={"slow": slow},
        daily={"slow": slow},
        weekly={"slow": slow},
    )
    runner = MaintenanceRunner(
        sleep_config, parts.bus, parts.kv, tiers, parts.clock, "Sun 05:00", lambda: True
    )
    await ended(parts.conversations, "C-1", 1_000.0)
    parts.clock.t += 6 * MIN
    await asyncio.gather(*(runner.step() for _ in range(5)), runner.drain_end())
    assert peak == 1


async def test_a_paused_gate_holds_every_tier_and_stamps_nothing(database, sleep_config):
    parts = await build(database, sleep_config, long_age_s=3 * 3600)
    await ended(parts.conversations, "C-1", 1_000.0)
    parts.ready[0] = False
    before = await parts.kv.get(LONG_KEY)
    assert await parts.runner.step() == POLL_S
    assert parts.jobs.calls == []
    assert await parts.kv.get(LONG_KEY) == before
    parts.ready[0] = True
    await drain(parts.runner)
    assert parts.jobs.calls[:2] == ["ingest C-1", "capture C-1"]
    assert "long" in parts.jobs.calls


def worker_done(status: str = "done") -> WorkerEvent:
    return WorkerEvent(
        ts=0.0,
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        status=status,
        effort="low",
        summary="done",
        speech="The answer.",
        detail=None,
        sources=["AmbiguityWiki/wiki/concepts/ambiguity.md"],
        priority=2,
        cost_usd=0.1,
        error=None,
    )


async def test_shutdown_before_the_daily_slot_runs_the_daily_tier_once(database, sleep_config):
    parts = await build(database, sleep_config, datetime(2026, 11, 4, 23, 0))
    announced: list[float] = []
    await parts.runner.at_shutdown(announced.append)
    assert parts.jobs.calls.count("daily") == 1
    assert announced == [sleep_config.shutdown_cap_s]
    assert await parts.kv.get(DAILY_KEY) == "2026-11-04"
    assert parts.runner.covered_day().isoformat() == "2026-11-04"
    parts.clock.t = datetime(2026, 11, 5, 3, 30).timestamp()
    await drain(parts.runner)
    assert parts.jobs.calls.count("daily") == 1
    assert await parts.kv.get(DAILY_KEY) == "2026-11-05"

    morning = await build(database, sleep_config, datetime(2026, 11, 5, 10, 0))
    await morning.runner.at_shutdown(announced.append)
    assert "daily" not in morning.jobs.calls

    async def unchanged(day):
        return False

    quiet = await build(database, sleep_config, datetime(2026, 11, 4, 23, 0))
    unchanging = replace(quiet.jobs.tiers(), day_stale=unchanged)
    runner = MaintenanceRunner(
        sleep_config, quiet.bus, quiet.kv, unchanging, quiet.clock, "Sun 05:00", lambda: True
    )
    announced.clear()
    await runner.at_shutdown(announced.append)
    assert announced == [] and "daily" not in quiet.jobs.calls


async def test_a_cut_daily_tier_runs_only_its_missing_jobs_again(database, sleep_config):
    parts = await build(database, sleep_config, datetime(2026, 11, 5, 3, 31))
    await parts.kv.set(DAILY_KEY, "2026-11-04")
    parts.jobs.daily = ["daily", "night"]
    parts.jobs.blocking.add("night")
    runner = MaintenanceRunner(
        sleep_config, parts.bus, parts.kv, parts.jobs.tiers(), parts.clock, "Sun 05:00",
        lambda: True,
    )
    stepping = asyncio.create_task(drain(runner))
    await until(lambda: "night" in parts.jobs.calls)
    stepping.cancel()
    await asyncio.gather(stepping, return_exceptions=True)
    parts.jobs.calls.clear()
    parts.jobs.blocking.clear()
    again = MaintenanceRunner(
        sleep_config, parts.bus, parts.kv, parts.jobs.tiers(), parts.clock, "Sun 05:00",
        lambda: True,
    )
    await drain(again)
    assert "daily" not in parts.jobs.calls
    assert parts.jobs.calls.count("night") == 1
    assert await parts.kv.get(DAILY_KEY) == "2026-11-05"


async def test_shutdown_leaves_pursue_for_the_next_start_and_the_day_job_for_the_slot(
    database, sleep_config
):
    parts = await build(database, sleep_config, datetime(2026, 11, 4, 23, 0))
    parts.jobs.daily = ["daily", "day", "pursue"]
    parts.jobs.workers = {"pursue"}
    parts.jobs.day = {"day"}
    runner = MaintenanceRunner(
        sleep_config, parts.bus, parts.kv, parts.jobs.tiers(), parts.clock, "Sun 05:00",
        lambda: True,
    )
    await runner.at_shutdown(lambda cap: None)
    assert parts.jobs.calls == ["daily", "day"]
    assert await parts.kv.get(DAILY_KEY) == "2026-11-04"
    parts.clock.t = datetime(2026, 11, 5, 3, 30).timestamp()
    await drain(runner)
    daily = [call for call in parts.jobs.calls if call in {"daily", "day", "pursue"}]
    assert daily == ["daily", "day", "day", "pursue"]
    assert await parts.kv.get(DAILY_KEY) == "2026-11-05"
