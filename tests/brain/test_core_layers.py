from jarvis.brain.core_layers import CoreLayers
from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.personality import Personality
from jarvis.sleep.core_pass import CorePass
from tests.fakes.owner import owner
from tests.personality.samples import memory as memory_op
from tests.personality.samples import rule

CONSTITUTION = ["What I am", "Commitments", "Voice", "Boundaries", "How I grow"]


def layers(config: JarvisConfig, memory: MemoryStore) -> CoreLayers:
    return CoreLayers(Personality(config, memory, owner()), memory.memories, CONSTITUTION)


async def seed(memory: MemoryStore, config: JarvisConfig) -> list[str]:
    """Seeds the principles, the core facts and an outside fact, and returns their ids."""
    [preference, lesson] = await memory.memories.apply(
        [
            rule("Speak in plain words.", confidence=0.8),
            rule("Name the page you quote.", confidence=0.7, kind="lesson"),
        ],
        "lessons",
        "S-1",
    )
    [fact, pinned] = await memory.memories.apply(
        [
            memory_op("fact", "Maya runs the lab.", subject="the lab"),
            memory_op(
                "fact", "Maya's office is on floor four.", subject="the office", pinned=True
            ),
        ],
        "sleep_agent",
        "S-2",
    )
    await CorePass(memory.memories, config.memory).run()
    [outside] = await memory.memories.apply(
        [memory_op("fact", "The urn paper is from 1961.", subject="urns")],
        "sleep_agent",
        "S-3",
    )
    return [preference, lesson, fact, pinned, outside]


async def test_the_enclave_is_the_constitution_byte_for_byte(config, memory):
    enclave = layers(config, memory).enclave()
    assert enclave == Personality(config, memory, owner()).core.sections(CONSTITUTION)
    assert "## Boundaries\n" in enclave


async def test_the_mind_holds_every_core_memory_and_the_index(config, memory):
    preference, lesson, fact, pinned, outside = await seed(memory, config)
    parts, ids = await layers(config, memory).learned("mind")
    assert set(ids) == {preference, lesson, fact, pinned}
    assert len(parts) == 2
    lines = parts[0].splitlines()
    assert len(lines) == 4
    assert all(line.startswith("[Core]: ") for line in lines)
    assert f"[Core]: {preference}: Speak in plain words." in lines
    assert f"[Core]: {fact} | fact | Maya runs the lab." in lines
    assert parts[1].startswith("[Index]: urns | 1 fact")
    assert outside not in ids


async def test_a_worker_reads_what_the_mind_reads(config, memory):
    await seed(memory, config)
    core = layers(config, memory)
    assert await core.learned("worker") == await core.learned("mind")


async def test_reflection_holds_the_learned_principles_alone(config, memory):
    preference, lesson, fact, pinned, _ = await seed(memory, config)
    core = layers(config, memory)
    _, mind_ids = await core.learned("mind")
    parts, ids = await core.learned("reflection")
    assert ids == [memory_id for memory_id in mind_ids if memory_id in {preference, lesson}]
    assert len(parts) == 1
    assert fact not in parts[0] and pinned not in parts[0]
    assert "Maya" not in parts[0] and "[Index]" not in parts[0]


async def test_reflection_with_facts_alone_in_the_core_gets_nothing(config, memory):
    await memory.memories.apply(
        [memory_op("fact", "Maya runs the lab.", subject="the lab")], "sleep_agent", "S-1"
    )
    await CorePass(memory.memories, config.memory).run()
    core = layers(config, memory)
    assert await core.learned("reflection") == ([], [])
    parts, _ = await core.learned("mind")
    assert len(parts) == 1 and parts[0].startswith("[Core]: ")
