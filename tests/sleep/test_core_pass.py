from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.sleep.core_pass import CorePass
from tests.personality.samples import memory, rule
from tests.sleep.gist_samples import set_column

DAY_S = 86_400.0
NOW = 1_800_000_000.0


async def test_core_ranks_conduct_style_open_threads_and_facts(
    store: MemoryStore, config: JarvisConfig
):
    rules = await store.memories.apply(
        [
            rule("Use mute when the speech is for someone else.", about="process"),
            rule("Do not announce that you are present.", times_violated=4, confidence=0.6),
            rule("Answer first.", confidence=0.9),
            rule("Short in voice.", stage="candidate"),
            rule("Inferred candidate.", stage="candidate", explicit=False),
            rule("Raw observation.", stage="observation"),
        ],
        "lessons",
        "S-1",
    )
    [question] = await store.memories.apply(
        [memory("anticipation", "Ask Denis what 'the second plan' meant.")], "sleep_agent", "S-2"
    )
    [low, high] = await store.memories.apply(
        [
            memory("fact", "Denis drinks tea.").model_copy(update={"importance": 0.3}),
            memory("fact", "Denis founds a startup.").model_copy(update={"importance": 0.8}),
        ],
        "sleep_agent",
        "S-3",
    )
    await store.memories.apply(
        [
            memory("fact", "Denis's diagnosis.").model_copy(update={"visibility": "private"}),
            memory("stance", "Robotics is hard.", topic="robotics"),
        ],
        "sleep_agent",
        "S-4",
    )
    ids = await CorePass(store.memories, config.memory).run()
    assert ids == [rules[0], rules[1], rules[2], rules[3], question, high, low]
    assert [m.id for m in await store.memories.core()] == ids


async def test_an_equally_important_newer_fact_ranks_first(
    store: MemoryStore, config: JarvisConfig
):
    [older] = await store.memories.apply(
        [memory("fact", "Alex lives in Munich.")], "sleep_agent", "S-1"
    )
    [newer] = await store.memories.apply(
        [memory("fact", "Denis works on Jarvis.")], "sleep_agent", "S-2"
    )
    assert await CorePass(store.memories, config.memory).run() == [newer, older]


async def test_core_fills_the_budget_and_clears_the_previous_core(
    store: MemoryStore, config: JarvisConfig
):
    ids = await store.memories.apply(
        [memory("fact", "x" * 399) for _ in range(3)], "sleep_agent", "S-1"
    )
    small = config.memory.model_copy(update={"core_budget_tokens": 200})
    assert len(await CorePass(store.memories, small).run()) == 2
    await store.memories.apply(
        [memory("fact", "y" * 399).model_copy(update={"importance": 0.9})], "sleep_agent", "S-2"
    )
    tiny = config.memory.model_copy(update={"core_budget_tokens": 100})
    [only] = await CorePass(store.memories, tiny).run()
    assert only not in ids
    assert [m.core_rank for m in await store.memories.get(ids)] == [None, None, None]


async def test_a_fact_in_use_enters_the_core(store: MemoryStore, config: JarvisConfig):
    [fact] = await store.memories.apply(
        [memory("fact", "Denis drinks tea.")], "sleep_agent", "S-1"
    )
    await set_column(store, fact, strength=10.0, last_accessed_ts=NOW - 5 * DAY_S)
    core = CorePass(store.memories, config.memory, now=lambda: NOW)
    assert await core.run() == [fact]


async def test_a_fact_unused_for_longer_than_its_stability_stays_out(
    store: MemoryStore, config: JarvisConfig
):
    [fact] = await store.memories.apply(
        [memory("fact", "Denis drinks tea.")], "sleep_agent", "S-1"
    )
    await set_column(store, fact, strength=2.3, last_accessed_ts=NOW - 10 * DAY_S)
    core = CorePass(store.memories, config.memory, now=lambda: NOW)
    assert await core.run() == []


async def test_a_pinned_fact_enters_whatever_its_retrievability(
    store: MemoryStore, config: JarvisConfig
):
    [fact] = await store.memories.apply(
        [memory("fact", "Alex's sister's birthday is the 4th of June.", pinned=True)],
        "sleep_agent",
        "S-1",
    )
    await set_column(store, fact, strength=1.0, last_accessed_ts=NOW - 365 * DAY_S)
    core = CorePass(store.memories, config.memory, now=lambda: NOW)
    assert await core.run() == [fact]


async def test_pinned_memories_rank_after_rules_and_before_open_threads(
    store: MemoryStore, config: JarvisConfig
):
    [conduct] = await store.memories.apply(
        [rule("Answer first.", about="process")], "lessons", "S-1"
    )
    [pinned] = await store.memories.apply(
        [memory("fact", "Alex's sister's birthday is the 4th of June.", pinned=True)],
        "sleep_agent",
        "S-2",
    )
    [question] = await store.memories.apply(
        [memory("anticipation", "Ask Denis what 'the second plan' meant.")], "sleep_agent", "S-3"
    )
    assert await CorePass(store.memories, config.memory).run() == [conduct, pinned, question]
