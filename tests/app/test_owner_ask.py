from types import SimpleNamespace

from jarvis.app.owner_ask import OwnerAsk
from jarvis.contracts import WorkerTaskRecord
from tests.contracts.samples import WORKER_TASK_RECORD


class FakeOwner:
    """A stand-in for `OwnerTurn` that records each turn and returns a set answer."""

    def __init__(self, own: bool):
        self._own = own
        self.asked: list[str | None] = []

    async def holds(self, turn_id: str | None) -> bool:
        """Records `turn_id` and returns the configured answer."""
        self.asked.append(turn_id)
        return self._own


class FakeTasks:
    """A stand-in for `TaskStore` whose `get` returns a configured record."""

    def __init__(self, record: WorkerTaskRecord | None):
        self._record = record

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the configured record."""
        return self._record


class FakeTurns:
    """A stand-in for `TurnLog` whose `last_user_turn` returns a configured turn."""

    def __init__(self, turn: SimpleNamespace | None):
        self._turn = turn

    async def last_user_turn(self) -> SimpleNamespace | None:
        """Returns the configured turn."""
        return self._turn


def _record(owner_started: bool = True) -> WorkerTaskRecord:
    return WORKER_TASK_RECORD.model_copy(
        update={"conversation_id": "C-1", "owner_started": owner_started, "created_ts": 10.0}
    )


def _turn(conversation_id: str = "C-1", t_start: float = 200.0) -> SimpleNamespace:
    return SimpleNamespace(turn_id="T-1", conversation_id=conversation_id, t_start=t_start)


async def test_the_owners_turn_after_the_show_holds():
    owner = FakeOwner(True)
    ask = OwnerAsk(FakeTurns(_turn()), owner, FakeTasks(_record()), lambda: "C-1")
    assert await ask.holds("K-1", 100.0) is True
    assert owner.asked == ["T-1"]


async def test_a_turn_before_the_show_fails():
    owner = FakeOwner(True)
    ask = OwnerAsk(FakeTurns(_turn(t_start=50.0)), owner, FakeTasks(_record()), lambda: "C-1")
    assert await ask.holds("K-1", 100.0) is False


async def test_a_guests_turn_fails():
    owner = FakeOwner(False)
    ask = OwnerAsk(FakeTurns(_turn()), owner, FakeTasks(_record()), lambda: "C-1")
    assert await ask.holds("K-1", 100.0) is False


async def test_the_turn_that_started_the_task_fails():
    owner = FakeOwner(True)
    ask = OwnerAsk(FakeTurns(_turn(t_start=5.0)), owner, FakeTasks(_record()), lambda: "C-1")
    assert await ask.holds("K-1", 0.0) is False


async def test_a_turn_after_the_tasks_start_holds_with_no_show():
    owner = FakeOwner(True)
    ask = OwnerAsk(FakeTurns(_turn(t_start=20.0)), owner, FakeTasks(_record()), lambda: "C-1")
    assert await ask.holds("K-1", 0.0) is True
