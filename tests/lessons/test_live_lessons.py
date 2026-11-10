import pytest

from jarvis.lessons import LessonsConsolidator
from jarvis.sdk import ClaudeGateway
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.sleep.samples import seed

LINES = [
    ("user", "How many urns were in Ellsberg's two-colour experiment?"),
    ("assistant", "Two urns, one with known odds and one with unknown odds. So, in short, two "
                  "urns: one known and one unknown."),
    ("user", "Jarvis, stop summarising what you just said."),
    ("assistant", "Understood."),
]


@pytest.mark.sdk
async def test_live_capture_yields_one_explicit_candidate(store, bus, config):
    await seed(
        store,
        [
            turn(f"T-{i}", "C-live", 1_000.0 + 10 * i, text, speaker=speaker)
            for i, (speaker, text) in enumerate(LINES)
        ],
    )
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    await LessonsConsolidator(gateway, store, bus, owner(), config).capture("C-live")
    memories = await store.memories.by_kind(["preference", "lesson"])
    candidates = [memory for memory in memories if memory.attrs["stage"] == "candidate"]
    assert len(candidates) == 1
    assert candidates[0].attrs["explicit"]
    assert candidates[0].confidence == 0.8
    assert (await store.conversations.previous()).captured_ts is not None
