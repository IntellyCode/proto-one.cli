import math
import time
from types import SimpleNamespace

import numpy as np
import pytest

from jarvis.contracts import MemoryOp
from jarvis.lessons import LessonsConsolidator
from jarvis.memory import memory_repository
from jarvis.sdk import ClaudeGateway
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.sleep.samples import seed

DAY = 86_400.0
WISH_TEXTS = (
    "Put the figure first; the explanation can follow.",
    "I want the number up front, with the explanation after it.",
    "Lead with the figure; the reasoning can come after.",
)


def unit(cosine: float, axis: int) -> np.ndarray:
    vector = np.zeros(768, dtype=np.float32)
    vector[0] = cosine
    vector[axis] = math.sqrt(1 - cosine * cosine)
    return vector


GROUP_VECTORS = {
    WISH_TEXTS[0]: unit(1.0, 1),
    WISH_TEXTS[1]: unit(0.95, 1),
    WISH_TEXTS[2]: unit(0.95, 2),
}

LINES = [
    ("user", "How many urns were in Ellsberg's two-colour experiment?"),
    ("assistant", "Two urns, one with known odds and one with unknown odds. So, in short, two "
                  "urns: one known and one unknown."),
    ("user", "Jarvis, stop summarising what you just said."),
    ("assistant", "Understood."),
]


def observation(text: str, conversation_id: str) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind="preference",
        target_id=None,
        text=text,
        attrs={
            "stage": "observation",
            "explicit": False,
            "about": "style",
            "scope_tags": ["voice"],
            "version": 1,
            "quote": text,
            "turn_id": "T-1",
            "polarity": "like",
            "relation": None,
            "error_class": None,
            "what_went_wrong": None,
            "conversation_id": conversation_id,
        },
        importance=0.5,
        confidence=None,
        scope=None,
    )


@pytest.mark.sdk
async def test_live_nightly_turns_a_recurring_wish_into_a_candidate(
    store, bus, config, monkeypatch
):
    clock = {"ts": time.time() - 4 * DAY}
    with monkeypatch.context() as patch:
        patch.setattr(
            memory_repository, "time", SimpleNamespace(time=lambda: clock["ts"])
        )
        first = await store.memories.apply(
            [observation(WISH_TEXTS[0], "C-1")], "lessons", "S-1"
        )
        clock["ts"] += 2 * DAY
        second = await store.memories.apply(
            [observation(WISH_TEXTS[1], "C-2")], "lessons", "S-2"
        )
        clock["ts"] += 2 * DAY
        third = await store.memories.apply(
            [observation(WISH_TEXTS[2], "C-3")], "lessons", "S-3"
        )
    embedder = store.embedder
    documents = embedder.documents

    async def grouped(texts: list[str]):
        if texts and all(text in GROUP_VECTORS for text in texts):
            return np.stack([GROUP_VECTORS[text] for text in texts])
        return await documents(texts)

    monkeypatch.setattr(embedder, "documents", grouped)
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    await LessonsConsolidator(gateway, store, bus, owner(), config).nightly()
    inferred = [
        memory
        for memory in await store.memories.by_kind(["preference", "lesson"])
        if memory.attrs["stage"] != "observation"
    ]
    [candidate] = inferred
    assert set(candidate.attrs["observation_ids"]) == {*first, *second, *third}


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
