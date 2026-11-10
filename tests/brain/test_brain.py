import asyncio

import pytest

from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import TurnRecorded
from jarvis.memory import MemoryStore
from tests.brain.fakes import FakeLexicon, FakeTasks
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner
from tests.memory.samples import TURN_RECORD


async def test_close_closes_the_responder_when_the_voice_raises(
    config: JarvisConfig,
    gateway: FakeClaudeGateway,
    memory: MemoryStore,
    tasks: FakeTasks,
    bus: EventBus,
):
    gateway.script("responder")
    gateway.script("voice")
    gateway.script("voice")
    brain = Brain(config, gateway, memory, tasks, None, lambda n: [], bus, lambda: False, owner())
    await brain.start()
    await brain.voice.start()

    async def failing_close():
        raise RuntimeError("voice close failed")

    brain.voice.close = failing_close
    with pytest.raises(RuntimeError, match="voice close failed"):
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
    brain = Brain(
        config, gateway, memory, tasks, None, None, bus, lambda: False, owner(), lexicon=lexicon
    )
    assert brain.tools.names == names
    prompt = await brain.context.session_prompt("responder-1", None, [])
    terms = "Names and terms Denis uses: Knightian, Ellsberg"
    assert (terms in prompt.path.read_text()) is (lexicon is not None)


async def test_the_voice_connects_with_its_prompt(config, gateway, memory, tasks, bus):
    gateway.script("responder")
    gateway.script("voice")
    gateway.script("voice")
    brain = Brain(config, gateway, memory, tasks, None, None, bus, lambda: False, owner())
    assert await brain.start() == "ready"
    assert await brain.voice.start() == "ready"
    await brain.close()
    jobs = [options["job_id"] for options in gateway.opens if options["role"] == "voice"]
    assert [job.split("-")[0] for job in jobs] == ["voice"]
    voice = next(options for options in gateway.opens if options["job_id"].startswith("voice-"))
    assert (voice["effort"], voice["thinking"], voice["max_turns"]) == ("low", "disabled", 1)
    prompt = voice["system_prompt"]
    assert prompt.name.startswith("voice-")
    assert "## How I talk now" in prompt.read_text()


async def test_the_voice_reads_its_rendered_prompt(config, gateway, memory, tasks, bus):
    brain = Brain(
        config, gateway, memory, tasks, None, None, bus, lambda: False, owner("Theo")
    )
    gateway.script("voice")
    gateway.script("voice")
    await brain.voice.start()
    await brain.voice.close()
    for options in gateway.opens:
        text = options["system_prompt"].read_text()
        assert "Theo" in text and "{owner}" not in text
    assert any(o["system_prompt"].name.startswith("voice-") for o in gateway.opens)


async def test_the_voice_prompt_renders_again_after_the_owner_is_named(
    config, gateway, memory, tasks, bus
):
    named = owner(None)
    brain = Brain(config, gateway, memory, tasks, None, None, bus, lambda: False, named)
    gateway.script("responder")
    await brain.start()
    prompt = config.paths.data_dir / "run" / "prompts" / "voice.md"
    assert "Theo" not in prompt.read_text()
    named.name = "Theo"
    bus.publish(TurnRecorded(ts=0.0, record=TURN_RECORD))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if "Theo" in prompt.read_text():
            break
    assert "Theo" in prompt.read_text()
    await brain.close()
