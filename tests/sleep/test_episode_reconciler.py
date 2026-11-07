from datetime import date

import pytest

from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sleep.episode_reconciler import EpisodeReconciler
from jarvis.sleep.sentence_checker import SentenceChecker
from tests.memory.samples import add, turn
from tests.sleep.conftest import ROOT
from tests.sleep.samples import TIDE_TASKS, TIDE_TURNS, STALE_EPISODE, reply, seed, verdicts

ROUTING = "C-917J"
ROUTING_TURNS = [
    turn("T-H", ROUTING, 8_000.0, "Hey Jarvis, are those two research tasks still running?",
         speaker="user"),
    turn("T-ZF4", ROUTING, 8_010.0, "No, I was wrong to say they were running; no tasks are "
         "queued or running.", speaker="assistant"),
    turn("T-MN", ROUTING, 8_020.0, "I read those answers. Maybe you save them in the memory.",
         speaker="user"),
    turn("T-T6E", ROUTING, 8_030.0, "I can't save them myself, so I'll flag this as a development "
         "request for you to route.", speaker="assistant"),
]
ROUTING_FIRST = "Denis checked whether two wiki research tasks were running, and none were."
ROUTING_EPISODE = (
    f"{ROUTING_FIRST} Jarvis cannot write to memory from this conversation, so the save request "
    "stays open for routing."
)
SAVED_FACT = "Two wiki research tasks are finished, and Denis has read both answers."


@pytest.fixture
def reconciler(gateway, store, config) -> EpisodeReconciler:
    prompts = PromptLibrary(ROOT / "config" / "prompts", config.paths.data_dir / "run", "Denis")
    checker = SentenceChecker(gateway, prompts, config.sleep.check_budget_usd)
    return EpisodeReconciler(gateway, checker, store, config)


async def episode(store: MemoryStore, text: str, turns, **attrs) -> str:
    [memory_id] = await store.memories.apply(
        [
            add(
                "episode",
                text,
                attrs={
                    "conversation_id": turns[0].conversation_id,
                    "t_start": turns[0].t_start,
                    "t_end": turns[-1].t_end,
                    "n_turns": len(turns),
                    "topics": ["tasks"],
                    **attrs,
                },
                source_turn_ids=[record.turn_id for record in turns],
            )
        ],
        "sleep_agent",
        "S-0",
    )
    return memory_id


async def memory_count(store: MemoryStore) -> int:
    row = await store.database.run(
        lambda connection: connection.execute("SELECT COUNT(*) FROM memories").fetchone()
    )
    return row[0]


async def run_id(store: MemoryStore, memory_id: str) -> str:
    row = await store.database.run(
        lambda connection: connection.execute(
            "SELECT run_id FROM memories WHERE id = ?", (memory_id,)
        ).fetchone()
    )
    return row[0]


async def test_stale_episode_is_superseded_with_the_task_state(reconciler, gateway, store):
    await seed(store, TIDE_TURNS, TIDE_TASKS)
    stale_id = await episode(store, STALE_EPISODE, TIDE_TURNS)
    gateway.script("verifier", reply(verdicts(2)))
    await reconciler.run()
    [prompt] = gateway.sessions[0].prompts
    assert "still open" not in prompt.split("Sentences:")[1]
    assert "K-WMK | done |" in prompt
    [stale] = await store.memories.get([stale_id])
    assert stale.status == "archived"
    [corrected] = await store.memories.by_kind(["episode"])
    assert corrected.supersedes_id == stale_id
    assert corrected.text == (
        "Denis asked about weather versus climate, then about the harmonic tide "
        "versus the spectral tide model. Jarvis answered both, and the wiki comparison was "
        "also queued as a worker task. The background task \"How do the harmonic tide and "
        "the spectral tide model differ?\" is done, and its answer was delivered. The "
        "background task \"Can storm surges explain the higher spring tides?\" is done, "
        "and its answer was delivered."
    )
    assert corrected.attrs["corrected_reason"] == "task_state"
    assert corrected.attrs["task_ids"] == ["K-WMK", "K-4Z2"]
    assert corrected.attrs["open_task_ids"] == []
    assert corrected.attrs["reconciled_ts"] is not None
    assert await run_id(store, corrected.id) == f"reconcile-{date.today().isoformat()}"

    count = await memory_count(store)
    await reconciler.run()
    assert len(gateway.opens) == 1
    assert await memory_count(store) == count


async def test_every_existing_episode_is_checked_once_against_its_records(
    reconciler, gateway, store
):
    await seed(store, TIDE_TURNS, TIDE_TASKS)
    await seed(store, ROUTING_TURNS)
    other = [turn("T-V4", "C-V4", 9_000.0, "What is political risk?", speaker="user")]
    await seed(store, other)
    await store.memories.apply(
        [add("fact", SAVED_FACT, source_turn_ids=["T-MN"])], "sleep_agent", "S-0"
    )
    stale_id = await episode(store, STALE_EPISODE, TIDE_TURNS)
    routing_id = await episode(store, ROUTING_EPISODE, ROUTING_TURNS)
    sound_id = await episode(store, "Denis asked what political risk is.", other)
    gateway.script("verifier", reply(verdicts(2)))
    gateway.script("verifier", reply(verdicts(2, unsupported=[1])))
    gateway.script("verifier", reply(verdicts(1)))
    await reconciler.run()
    routing_prompt = gateway.sessions[1].prompts[0]
    assert "Memories Jarvis stored from this conversation:\n[" in routing_prompt
    assert SAVED_FACT in routing_prompt
    assert "Task records, current status:\nnone" in routing_prompt
    archived = await store.memories.get([stale_id, routing_id])
    assert [memory.status for memory in archived] == ["archived", "archived"]
    active = {memory.supersedes_id: memory for memory in await store.memories.by_kind(["episode"])}
    assert active[routing_id].text == ROUTING_FIRST
    assert active[routing_id].attrs["corrected_reason"] == "task_state"
    assert active[routing_id].attrs["task_ids"] == []
    assert active[stale_id].attrs["corrected_reason"] == "task_state"
    [sound] = await store.memories.get([sound_id])
    assert sound.status == "active"
    assert sound.attrs["reconciled_ts"] is not None
    assert "corrected_reason" not in sound.attrs

    await reconciler.run()
    assert len(gateway.opens) == 3


async def test_checked_new_episodes_and_episodes_with_open_tasks_wait(reconciler, gateway, store):
    running = [TIDE_TASKS[0], TIDE_TASKS[1].model_copy(update={"status": "running"})]
    await seed(store, TIDE_TURNS, running)
    await seed(store, ROUTING_TURNS)
    await episode(store, STALE_EPISODE, TIDE_TURNS, task_ids=["K-WMK", "K-4Z2"])
    await episode(store, ROUTING_EPISODE, ROUTING_TURNS, task_ids=[], open_task_ids=[])
    await store.memories.apply([add("episode", "A quiet Tuesday.")], "sleep_agent", "S-0")
    await reconciler.run()
    assert gateway.opens == []
    assert all(
        "reconciled_ts" not in memory.attrs
        for memory in await store.memories.by_kind(["episode"])
    )


async def test_verifier_budget_refused_run_writes_nothing(reconciler, gateway, store):
    await seed(store, TIDE_TURNS, TIDE_TASKS)
    await episode(store, STALE_EPISODE, TIDE_TURNS)
    gateway.denied.add("verifier")
    count = await memory_count(store)
    await reconciler.run()
    assert gateway.opens == []
    assert await memory_count(store) == count
