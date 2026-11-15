from jarvis.app.task_presence import ABSENT, TaskPresence
from jarvis.brain.approval_gate import CURRENT
from jarvis.contracts import WorkerTaskRecord
from tests.contracts.samples import WORKER_TASK_RECORD


class FakeOwner:
    """A stand-in for `OwnerTurn` that answers presence from the turn's voice and age."""

    def __init__(self, owner: bool = True, age_s: float = 0.0):
        self._owner = owner
        self._age_s = age_s
        self.asked: list[tuple[str, float, float]] = []

    async def present(self, conversation_id: str, within_s: float, now: float) -> bool:
        """Records the question and answers whether the turn is the owner's and recent enough."""
        self.asked.append((conversation_id, within_s, now))
        return self._owner and self._age_s <= within_s


class FakeTasks:
    """A stand-in for `TaskStore` whose `get` returns a configured record."""

    def __init__(self, record: WorkerTaskRecord | None):
        self._record = record
        self.asked: list[str] = []

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Records `task_id` and returns the configured record."""
        self.asked.append(task_id)
        return self._record


async def absence_of(presence: TaskPresence) -> str:
    token = CURRENT.set(("K-1", None))
    try:
        return await presence.absence()
    finally:
        CURRENT.reset(token)


def record_in(conversation_id: str | None) -> WorkerTaskRecord:
    return WORKER_TASK_RECORD.model_copy(update={"conversation_id": conversation_id})


async def test_the_owner_present_opens_the_tools():
    owner = FakeOwner()
    presence = TaskPresence(owner, FakeTasks(record_in("C-1")), lambda: "C-1", 600.0, lambda: 42.0)
    assert await absence_of(presence) == ""
    assert owner.asked == [("C-1", 600.0, 42.0)]


async def test_a_closed_conversation_refuses():
    owner = FakeOwner()
    presence = TaskPresence(owner, FakeTasks(record_in("C-1")), lambda: "C-2", 600.0, lambda: 42.0)
    assert await absence_of(presence) == ABSENT
    assert owner.asked == []


async def test_another_voice_refuses():
    owner = FakeOwner(owner=False)
    presence = TaskPresence(owner, FakeTasks(record_in("C-1")), lambda: "C-1", 600.0, lambda: 42.0)
    assert await absence_of(presence) == ABSENT
    assert owner.asked == [("C-1", 600.0, 42.0)]


async def test_stale_words_refuse():
    owner = FakeOwner(age_s=700.0)
    presence = TaskPresence(owner, FakeTasks(record_in("C-1")), lambda: "C-1", 600.0, lambda: 42.0)
    assert await absence_of(presence) == ABSENT
    assert owner.asked == [("C-1", 600.0, 42.0)]
