import pytest

from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from tests.brain.fakes import FakeLexicon, FakeTasks
from tests.fakes import FakeClaudeGateway


async def test_close_closes_the_responder_when_the_bridge_raises(
    config: JarvisConfig,
    gateway: FakeClaudeGateway,
    memory: MemoryStore,
    tasks: FakeTasks,
    bus: EventBus,
):
    gateway.script("responder")
    for _ in range(3):
        gateway.script("bridge")
    brain = Brain(config, gateway, memory, tasks, None, lambda n: [], bus, lambda: False)
    await brain.start()

    async def failing_close():
        raise RuntimeError("bridge close failed")

    brain.bridge.close = failing_close
    with pytest.raises(RuntimeError, match="bridge close failed"):
        await brain.close()
    [responder] = [
        session
        for options, session in zip(gateway.opens, gateway.sessions, strict=True)
        if options["role"] == "responder"
    ]
    assert responder.closed


@pytest.mark.parametrize(
    ("lexicon", "names"),
    [
        (None, ["start_task", "task_status", "cancel_task", "recall_deep", "remember"]),
        (
            FakeLexicon(),
            [
                "start_task",
                "task_status",
                "cancel_task",
                "recall_deep",
                "remember",
                "lexicon_correct",
            ],
        ),
    ],
)
async def test_the_shared_lexicon_brings_lexicon_correct_and_the_terms_line(
    config, gateway, memory, tasks, bus, lexicon, names
):
    brain = Brain(config, gateway, memory, tasks, None, None, bus, lambda: False, lexicon=lexicon)
    assert brain.tools.names == names
    prompt = await brain.context.session_prompt("responder-1", None, [])
    terms = "Names and terms Denis uses: Knightian, Ellsberg"
    assert (terms in prompt.path.read_text()) is (lexicon is not None)


async def test_the_narrator_and_the_bridge_connect_with_their_prompts(
    config, gateway, memory, tasks, bus
):
    brain = Brain(config, gateway, memory, tasks, None, None, bus, lambda: False)
    gateway.script("responder")
    gateway.script("bridge")
    gateway.script("bridge")
    await brain.start()
    await brain.close()
    lanes = [options for options in gateway.opens if options["role"] == "bridge"]
    names = sorted(options["system_prompt"].name for options in lanes)
    assert names == ["bridge.md", "narrator.md"]
    assert all(session.closed for session in gateway.sessions)
    run = config.paths.data_dir / "run"
    assert (run / "prompts" / "narrator.md").read_text().startswith("You are Jarvis.")


async def test_the_bridge_reads_its_rendered_prompt(config, gateway, memory, tasks, bus):
    theo = config.model_copy(
        update={"owner": config.owner.model_copy(update={"name": "Theo"})}
    )
    brain = Brain(theo, gateway, memory, tasks, None, None, bus, lambda: False)
    gateway.script("bridge")
    await brain.bridge.start()
    await brain.bridge.close()
    [options] = gateway.opens
    assert options["system_prompt"] == config.paths.data_dir / "run" / "prompts" / "bridge.md"
    text = options["system_prompt"].read_text()
    assert "the moment\nTheo stops" in text and "{owner}" not in text
