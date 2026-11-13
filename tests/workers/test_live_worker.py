import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import TaskRequest
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.workers.task_worker import TaskWorker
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
        config.workers.model_copy(update={"deny_read": [], "trusted_folders": []}),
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
