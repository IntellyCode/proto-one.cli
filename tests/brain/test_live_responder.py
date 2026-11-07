import asyncio
import re
import time
from pathlib import Path

import pytest
from loguru import logger

from jarvis.brain import Brain
from jarvis.brain.aside_validator import AsideValidator
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.sdk import ClaudeGateway
from tests.brain.fakes import FakeTasks
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import turn

ECONOMICS = (
    "Here's a hard one from the ambiguity literature. If investors are ambiguity averse in the "
    "maxmin sense, can that alone explain why they hold so few assets, even when diversifying "
    "costs nothing? And does the effect survive once they can learn about the returns over time?"
)


@pytest.mark.sdk
async def test_a_hard_question_through_the_opus_mind_with_the_narrator(tmp_path: Path):
    defaults = JarvisConfig.load(Path("config/jarvis.yaml"))
    config = defaults.model_copy(
        update={
            "paths": defaults.paths.model_copy(update={"data_dir": tmp_path}),
            "bridge": defaults.bridge.model_copy(update={"enabled": False}),
        }
    )
    bus = EventBus(asyncio.get_running_loop())
    memory = MemoryStore(config, bus, FakeEmbedder())
    await memory.open()
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    brain = Brain(config, gateway, memory, FakeTasks(), None, None, bus)
    await brain.start()
    now = time.time()
    await memory.conversations.open("C-1", now)
    hard = turn("T-1", "C-1", now, ECONOMICS, speaker="user")
    await memory.turns.append(hard)
    verdicts: list[str] = []
    sink = logger.add(lambda line: verdicts.append(line.record["message"]), level="INFO")
    started = time.monotonic()
    timeline = [
        (time.monotonic() - started, chunk)
        async for chunk in brain.responder.respond(hard, None)
    ]
    logger.remove(sink)
    result = brain.responder.last_result
    mind_usd = await memory.runs.spent_today("responder")
    narrator_usd = await memory.runs.spent_today("bridge")
    await brain.close()
    await memory.close()
    first_answer = next(i for i, (_, chunk) in enumerate(timeline) if not chunk.endswith("\n"))
    asides = [(at, chunk.strip()) for at, chunk in timeline[:first_answer]]
    answer = "".join(chunk for _, chunk in timeline[first_answer:])
    narrated = [line for line in verdicts if line.startswith(("Aside over", "Mind "))]
    sentences = len(re.findall(r"[.!?](?:\s|$)", answer.strip()))
    print("\n" + "\n".join(narrated))
    print(f"asides: {asides}")
    print(f"first aside: {asides[0][0] if asides else None} s")
    print(f"first answer word: {timeline[first_answer][0]:.2f} s, {sentences} sentences")
    print(f"mind ${mind_usd:.4f}, narrator ${narrator_usd:.4f}, context {result.context_tokens}")
    print(f"answer: {answer}")
    assert answer.strip()
    assert not result.is_error
    validator = AsideValidator(config.narrator.min_words, config.narrator.max_words)
    assert all(validator.valid(text, []) for _, text in asides)
