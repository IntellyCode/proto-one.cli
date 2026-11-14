import asyncio
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from claude_agent_sdk import create_sdk_mcp_server
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import TaskRequest
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.workers.task_worker import TaskWorker
from jarvis.workers.worker_options import WorkerOptions
from jarvis.workers.worker_session import WorkerSession
from tests.fakes import FakeRunSink
from tests.workers.samples import running


@pytest.mark.sdk
async def test_one_low_task_reads_one_wiki_page(tmp_path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    wiki = config.paths.wiki_dir
    page = wiki / "AmbiguityWiki" / "wiki" / "concepts" / "ambiguity-aversion.md"
    sink = FakeRunSink()
    bus = EventBus(asyncio.get_running_loop())
    gateway = ClaudeGateway(config.claude, config.budget, sink, bus)

    async def context(request: TaskRequest) -> SimpleNamespace:
        return SimpleNamespace(
            system_prompt_path=Path("config/prompts/worker.md").resolve(),
            prompt=f"Read {page} and tell me the title of that page in one sentence.",
            injected_ids=[],
        )

    policy = WorkerPolicy(
        AccessConfig(deny_read=[]),
        config.workers.model_copy(update={"trusted_folders": []}),
        config.paths.model_copy(
            update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
        ),
        tmp_path,
    )
    worker = TaskWorker(gateway, context, config.workers, wiki, policy, bus=bus)
    started = time.monotonic()
    record = await worker.run(running(task_id="K-live", effort="low"))
    logger.info("Live worker: {:.1f} s, ${:.4f}", time.monotonic() - started, record.cost_usd)
    assert record.speech
    paths = [(wiki / source).resolve() for source in record.sources]
    assert any(path.is_relative_to(wiki.resolve()) and path.is_file() for path in paths)
    [run] = sink.runs
    assert run.role == "worker"
    assert run.effort == "low"


@pytest.mark.sdk
async def test_a_worker_session_remembers_every_round_across_two_reopens(tmp_path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    bus = EventBus(asyncio.get_running_loop())
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Reply in plain words, in one short sentence.\n")
    settings = tmp_path / "settings.json"
    settings.write_text('{"permissions": {"deny": []}}\n')
    options = WorkerOptions(
        effort="low",
        job_id="K-live-rounds",
        system_prompt=prompt,
        cwd=tmp_path,
        tools=[],
        read_roots=[tmp_path],
        write_roots=[],
        writes=False,
        trusted=False,
        settings=settings,
        deny=[],
        max_budget_usd=1.0,
        worker_mcp=create_sdk_mcp_server("jarvis"),
        mcp_tools=[],
        model="haiku",
    )
    session = WorkerSession(gateway, options, str(uuid.uuid4()), lambda kind, text, error: None)
    words = ["apple", "lantern"]
    for word in words:
        await asyncio.wait_for(
            session.run(f"Keep the word {word} in mind and reply with it.", []), 60
        )
        await session.close()
    text, _, _ = await asyncio.wait_for(
        session.run("Which two words did I ask you to keep in mind? Reply with both.", []), 60
    )
    await session.close()
    assert all(word in text.lower() for word in words)
