import asyncio
import threading
import time
from contextlib import suppress

from jarvis.app.loop_watch import STALL_HEADER, LoopWatch


async def until(condition, timeout: float = 2.0) -> None:
    """Waits for `condition` to hold, checking every millisecond, and asserts before `timeout`."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.001)


async def test_a_stalled_loop_writes_one_dump(tmp_path):
    dump_path = tmp_path / "stalls.log"
    watch = LoopWatch(0.05, dump_path)
    watch.start()
    task = asyncio.create_task(watch.run())
    try:
        await asyncio.sleep(0)
        deadline = time.monotonic() + 2.0
        while not (dump_path.exists() and STALL_HEADER in dump_path.read_text()):
            assert time.monotonic() < deadline
            time.sleep(0.001)
        await until(lambda: dump_path.exists() and STALL_HEADER in dump_path.read_text())
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        watch.stop()
    text = dump_path.read_text()
    assert text.count(STALL_HEADER) == 1
    assert "test_a_stalled_loop_writes_one_dump" in text


async def test_a_healthy_loop_writes_nothing(tmp_path):
    dump_path = tmp_path / "stalls.log"
    calls: list[float] = []

    def now() -> float:
        calls.append(time.monotonic())
        return calls[-1]

    watch = LoopWatch(0.05, dump_path, now)
    watch.start()
    task = asyncio.create_task(watch.run())
    try:
        await until(lambda: len(calls) >= 12)
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        watch.stop()
    assert not dump_path.exists()


async def test_the_thread_stops_when_run_ends(tmp_path):
    watch = LoopWatch(0.2, tmp_path / "stalls.log")
    watch.start()
    task = asyncio.create_task(watch.run())
    await asyncio.sleep(0)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    assert [t.name for t in threading.enumerate() if t.name == "loop-watch"] == []


def test_stop_ends_the_thread(tmp_path):
    watch = LoopWatch(0.2, tmp_path / "stalls.log")
    watch.start()
    watch.stop()
    assert [t.name for t in threading.enumerate() if t.name == "loop-watch"] == []


async def test_start_sets_the_beat_to_now(tmp_path):
    dump_path = tmp_path / "stalls.log"
    clock = [0.0]
    reads: list[float] = []

    def now() -> float:
        reads.append(clock[0])
        return clock[0]

    watch = LoopWatch(0.05, dump_path, now)
    clock[0] = 10.0
    watch.start()
    await until(lambda: len(reads) >= 5)
    watch.stop()
    assert not dump_path.exists()


def test_a_stopped_watch_starts_again(tmp_path):
    watch = LoopWatch(0.2, tmp_path / "stalls.log")
    watch.start()
    watch.stop()
    watch.start()
    assert watch._thread is not None and watch._thread.is_alive()
    watch.stop()
    assert [t.name for t in threading.enumerate() if t.name == "loop-watch"] == []
