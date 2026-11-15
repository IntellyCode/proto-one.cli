import asyncio
import time
from pathlib import Path

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.heartbeat.read_start import ReadStart
from jarvis.heartbeat.wiki_read_tick import WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.memory.database import Database
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.sdk_run_log import SdkRunLog
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.places.file_search import FileSearch
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.wiki import WikiReader
from tests.fakes.owner import owner
from tests.heartbeat.conftest import DEFAULTS, PROMPTS
from tests.heartbeat.samples import concerns


@pytest.mark.sdk
async def test_one_tick_on_one_wiki_page(tmp_path: Path):
    config = JarvisConfig.load(DEFAULTS)
    paths = config.paths
    database = Database()
    await database.open(tmp_path / "jarvis.db")
    runs = SdkRunLog(database, config.time.timezone)
    bus = EventBus(asyncio.get_running_loop())
    gateway = ClaudeGateway(config.claude, config.budget, runs, bus)
    embedder = Embedder(config.memory.embed_model, paths.models_dir)
    tick = WikiReadTick(
        gateway,
        config.heartbeat,
        WikiReader(paths.wiki_dir, lambda: ["AmbiguityWiki", "PoliticalRiskWiki"]),
        PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis"),
        concerns,
        paths.wiki_dir,
        WikiTopics(
            paths.wiki_dir,
            lambda: ["AmbiguityWiki", "PoliticalRiskWiki"],
            embedder,
            config.character.accumulation["cluster_cosine"],
        ),
        WorkerPolicy(
            AccessConfig(deny_read=[]),
            config.workers.model_copy(update={"trusted_folders": []}),
            config.paths.model_copy(
                update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
            ),
            tmp_path,
        ),
        FileSearch(
            paths.wiki_dir,
            [paths.data_dir],
            config.access.deny_read,
            config.heartbeat.find_files_top,
            config.heartbeat.list_folder_top,
            config.heartbeat.recent_days,
        ),
        MemoryRepository(database, embedder, config.memory),
    )
    started = time.monotonic()
    read, cost = await tick.run(ReadStart(page=None, steer=None), "H-live")
    rows = await database.run(
        lambda connection: connection.execute(
            "SELECT role, job_id, num_turns, cost_usd, stop_reason FROM sdk_runs"
        ).fetchall()
    )
    await database.close()
    logger.info(
        "Live heartbeat: {:.1f} s, ${}, runs {}, prediction {}, outcome {}",
        time.monotonic() - started,
        cost,
        [tuple(row) for row in rows],
        None if read is None else read.prediction,
        None if read is None else read.outcome,
    )
    assert cost is not None and cost > 0
    assert [tuple(row)[:2] for row in rows] == [
        ("heartbeat", "H-live"),
        ("heartbeat", "H-live"),
        ("heartbeat", "H-live"),
    ]
