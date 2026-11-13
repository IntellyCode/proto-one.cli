from types import SimpleNamespace

import numpy as np
import pytest

from jarvis.memory.pass_scope import PassScope
from tests.contracts.samples import PRINCIPLE_REVISION
from tests.memory.samples import add


class RecordingMemories:
    """Records the `apply` arguments and returns one id per op."""

    def __init__(self):
        self.calls = []

    async def apply(self, ops, author, run_id, vectors=None):
        """Records the call and returns one synthetic id per op."""
        self.calls.append((ops, author, run_id, vectors))
        return [f"M-{i}" for i in range(len(ops))]


class RecordingRevisions:
    """Records the appended principle revisions."""

    def __init__(self):
        self.calls = []

    async def append(self, revision):
        """Records the revision."""
        self.calls.append(revision)


class RecordingHeartbeats:
    """Records the tick and gist ingest markers."""

    def __init__(self):
        self.calls = []

    async def mark_ingested(self, ids):
        """Records the ingested tick ids."""
        self.calls.append(("ingested", ids))

    async def mark_gists_ingested(self, tick_ids):
        """Records the ingested gist tick ids."""
        self.calls.append(("gists", tick_ids))


class RecordingTasks:
    """Records the gisted task ids."""

    def __init__(self):
        self.calls = []

    async def mark_gisted(self, task_id):
        """Records the task id."""
        self.calls.append(task_id)


class RecordingKv:
    """Records the key-value pairs written."""

    def __init__(self):
        self.calls = []

    async def set(self, key, value):
        """Records the pair."""
        self.calls.append((key, value))


class RecordingTurns:
    """Records the corrected turns."""

    def __init__(self):
        self.calls = []

    async def correct_persons(self, persons):
        """Records the corrections."""
        self.calls.append(persons)
        return len(persons)


@pytest.fixture
def rig() -> SimpleNamespace:
    rig = SimpleNamespace()
    rig.memories = RecordingMemories()
    rig.revisions = RecordingRevisions()
    rig.heartbeats = RecordingHeartbeats()
    rig.tasks = RecordingTasks()
    rig.kv = RecordingKv()
    rig.turns = RecordingTurns()
    rig.scope = PassScope(
        rig.memories,
        rig.revisions,
        rig.heartbeats,
        rig.tasks,
        rig.kv,
        object(),
        object(),
        rig.turns,
    )
    return rig


async def test_apply_forwards_ops_author_run_and_vectors_to_the_repository(rig):
    ops = [add("fact", "A fact."), add("fact", "Another fact.")]
    vectors = np.ones((2, 8), dtype=np.float32)
    ids = await rig.scope.apply(ops, "sleep_agent", "S-1", vectors)
    assert ids == ["M-0", "M-1"]
    recorded_ops, author, run_id, recorded_vectors = rig.memories.calls[0]
    assert recorded_ops == ops
    assert author == "sleep_agent"
    assert run_id == "S-1"
    assert recorded_vectors is vectors


async def test_each_marker_reaches_its_store(rig):
    await rig.scope.append_revision(PRINCIPLE_REVISION)
    await rig.scope.mark_heartbeats_ingested(["H-1"])
    await rig.scope.mark_gists_ingested(["H-2"])
    await rig.scope.mark_task_gisted("K-1")
    assert rig.revisions.calls == [PRINCIPLE_REVISION]
    assert rig.heartbeats.calls == [("ingested", ["H-1"]), ("gists", ["H-2"])]
    assert rig.tasks.calls == ["K-1"]


async def test_kv_set_reaches_the_kv_store(rig):
    await rig.scope.kv_set("key", "value")
    assert rig.kv.calls == [("key", "value")]


async def test_correct_speakers_reaches_the_turn_log(rig):
    assert await rig.scope.correct_speakers({"T-1": "PN-L"}) == 1
    assert rig.turns.calls == [{"T-1": "PN-L"}]
