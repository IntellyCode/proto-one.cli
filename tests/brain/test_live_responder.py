import asyncio
import re
import time
from pathlib import Path

import pytest

from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import AnswerUnit
from jarvis.memory import MemoryStore
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.brain.fakes import FakeTasks
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.memory.samples import turn

ECONOMICS = (
    "Here's a hard one from the ambiguity literature. If investors are ambiguity averse in the "
    "maxmin sense, can that alone explain why they hold so few assets, even when diversifying "
    "costs nothing? And does the effect survive once they can learn about the returns over time?"
)


@pytest.mark.sdk
async def test_a_hard_question_through_the_responder(tmp_path: Path):
    defaults = JarvisConfig.load(Path("config/jarvis.yaml"))
    config = defaults.model_copy(
        update={
            "paths": defaults.paths.model_copy(update={"data_dir": tmp_path}),
        }
    )
    bus = EventBus(asyncio.get_running_loop())
    memory = MemoryStore(config, bus, FakeEmbedder())
    await memory.open()
    gateway = ClaudeGateway(config.claude, config.budget, memory.runs, bus)
    policy = WorkerPolicy(
        AccessConfig(deny_read=[]),
        config.workers.model_copy(update={"trusted_folders": []}),
        config.paths.model_copy(
            update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
        ),
        tmp_path,
    )
    brain = Brain(
        config, gateway, memory, FakeTasks(), None, None, bus, owner(), policy=policy
    )
    await brain.start()
    now = time.time()
    await memory.conversations.open("C-1", now)
    hard = turn("T-1", "C-1", now, ECONOMICS, speaker="user")
    await memory.turns.append(hard)
    started = time.monotonic()
    timeline = [
        (time.monotonic() - started, event.text)
        async for event in brain.responder.mind(hard)
        if isinstance(event, AnswerUnit)
    ]
    result = brain.responder.last_result
    mind_usd = await memory.runs.spent_today("responder")
    await brain.close()
    await memory.close()
    answer = "".join(chunk for _, chunk in timeline)
    sentences = len(re.findall(r"[.!?](?:\s|$)", answer.strip()))
    print(f"first answer word: {timeline[0][0]:.2f} s, {sentences} sentences")
    print(
        f"responder {config.claude.roles['responder']} ${mind_usd:.4f}, "
        f"context {result.context_tokens}"
    )
    print(f"answer: {answer}")
    assert answer.strip()
    assert not result.is_error
