import asyncio
from contextlib import suppress

import pytest

from jarvis.contracts import WorkerNotice
from jarvis.workers.worker_supervisor import WorkerSupervisor
from tests.turns.fakes import RecordingBus, VirtualClock


class FakeSession:
    """`WorkerSession` stand-in carrying the fields the supervisor reads."""

    def __init__(self, last_activity: float):
        self.last_activity = last_activity
        self.busy = True
        self.questions = 0
        self.stepped_in = False


class FakeWorker:
    """`TaskWorker` stand-in holding one session and its latest step."""

    def __init__(self, session: FakeSession):
        self.session = session
        self.step: tuple[float, str] | None = None

    def sessions(self):
        """Returns the session under the task id K-1."""
        return {"K-1": self.session}

    def last_step(self, task_id: str):
        """Returns the session's latest step, or None."""
        return self.step

    def core(self, task_id: str):
        """Returns the core that carries the task."""
        return "Core 1"


@pytest.fixture
async def rig():
    clock = VirtualClock()
    bus = RecordingBus()
    session = FakeSession(clock.now())
    worker = FakeWorker(session)
    supervisor = WorkerSupervisor(worker, bus, quiet_s=300.0, clock=clock.now, sleep=clock.sleep)
    task = asyncio.create_task(supervisor.run())
    await clock.advance(0)
    yield clock, bus, worker, session
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def test_a_worker_quiet_past_the_limit_raises_one_notice(rig):
    clock, bus, worker, session = rig
    worker.step = (clock.now(), "Read notes/a.md")
    clock.t += 301
    await clock.advance(30)
    await clock.advance(30)
    [notice] = bus.of(WorkerNotice)
    assert notice.kind == "quiet"
    assert notice.text == "K-1 quiet for 5 min; last step: Read notes/a.md"
    assert (notice.task_id, notice.core) == ("K-1", "Core 1")


async def test_a_new_step_arms_it_again(rig):
    clock, bus, worker, session = rig
    clock.t += 301
    await clock.advance(30)
    assert len(bus.of(WorkerNotice)) == 1
    session.last_activity = clock.now()
    clock.t += 301
    await clock.advance(30)
    assert len(bus.of(WorkerNotice)) == 2


async def test_a_waiting_question_is_not_quiet(rig):
    clock, bus, worker, session = rig
    session.questions = 1
    clock.t += 301
    await clock.advance(30)
    await clock.advance(30)
    assert bus.of(WorkerNotice) == []


async def test_a_clock_that_goes_backwards_raises_nothing_and_the_loop_continues(rig):
    clock, bus, worker, session = rig
    clock.t -= 10_000
    await clock.advance(30)
    await clock.advance(30)
    assert bus.of(WorkerNotice) == []
    clock.t = session.last_activity + 301
    await clock.advance(30)
    [notice] = bus.of(WorkerNotice)
    assert notice.kind == "quiet"
