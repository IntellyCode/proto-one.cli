import asyncio

import pytest

from jarvis.sdk.usage_gate import PAUSE_KEY, UsageGate
from tests.fakes.owner import owner
from tests.sdk.fakes import Clock, MemoryUsageStore, usage_config

LIMIT = "You've hit your 5-hour limit · resets 3:15am"


def gate(
    store: MemoryUsageStore | None = None,
    clock: Clock | None = None,
    sleep=None,
    **update,
) -> UsageGate:
    clock = clock or Clock()

    async def wait(delay: float):
        clock.t += delay

    return UsageGate(
        usage_config(**update), store or MemoryUsageStore(), owner(), clock, sleep or wait
    )


async def test_a_limit_starts_a_pause_that_persists():
    store = MemoryUsageStore()
    clock = Clock()
    usage = gate(store, clock)
    await usage.observe_limit(LIMIT)
    assert not usage.available
    assert usage.state == "paused_unknown"
    assert usage.seconds_until_probe() == 600
    restarted = gate(store, clock)
    await restarted.load()
    assert restarted.state == usage.state
    assert restarted.seconds_until_probe() == usage.seconds_until_probe()


async def test_a_known_reset_waits_for_the_reset_plus_the_grace():
    usage = gate()
    await usage.observe_limit(LIMIT, resets_at=1_000_100.0)
    assert usage.state == "paused_until"
    assert usage.seconds_until_probe() == pytest.approx(160.0)


async def test_a_success_clears_the_pause():
    store = MemoryUsageStore()
    usage = gate(store)
    await usage.observe_limit(LIMIT)
    await usage.observe_success()
    assert usage.available
    assert store.values[PAUSE_KEY] == ""
    restarted = gate(store)
    await restarted.load()
    assert restarted.available


async def test_each_failed_probe_doubles_the_wait_up_to_the_cap():
    usage = gate(probe_min_interval_s=600, probe_max_interval_s=3600)
    await usage.observe_limit(LIMIT)
    await usage.observe_failure()
    assert usage.seconds_until_probe() == 1200
    await usage.observe_failure()
    assert usage.seconds_until_probe() == 2400
    await usage.observe_failure()
    assert usage.seconds_until_probe() == 3600
    await usage.observe_failure()
    assert usage.seconds_until_probe() == 3600


async def test_a_restart_inside_the_window_keeps_the_probe_at_its_time():
    store = MemoryUsageStore()
    clock = Clock()
    usage = gate(store, clock)
    await usage.observe_limit(LIMIT)
    await usage.observe_failure()
    clock.t += 300
    restarted = gate(store, clock)
    await restarted.load()
    assert restarted.seconds_until_probe() == pytest.approx(900.0)
    probes: list[float] = []

    async def probe():
        probes.append(clock())
        return True

    async def sleep(delay: float):
        raise asyncio.CancelledError

    restarted = UsageGate(usage_config(), store, owner(), clock, sleep)
    await restarted.load()
    with pytest.raises(asyncio.CancelledError):
        await restarted.run(probe)
    assert probes == []
    assert not restarted.available


async def test_the_probe_runs_once_when_due_then_waits_its_interval():
    clock = Clock()
    probes: list[float] = []
    slept: list[float] = []

    async def probe():
        probes.append(clock.t)
        return False

    async def sleep(delay: float):
        slept.append(delay)
        clock.t += delay
        if probes:
            raise asyncio.CancelledError

    usage = UsageGate(
        usage_config(probe_min_interval_s=10), MemoryUsageStore(), owner(), clock, sleep
    )
    await usage.observe_limit(LIMIT)
    with pytest.raises(asyncio.CancelledError):
        await usage.run(probe)
    assert probes == [1_000_010.0]
    assert slept[-1] == 20.0


async def test_an_unreadable_record_reads_as_available():
    store = MemoryUsageStore()
    await store.set(PAUSE_KEY, "not json")
    usage = gate(store)
    await usage.load()
    assert usage.available
