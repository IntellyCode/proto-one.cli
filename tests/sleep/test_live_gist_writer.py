import asyncio
from pathlib import Path

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory.database import Database
from jarvis.memory.sdk_run_log import SdkRunLog
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.gist_verifier import GistVerifier
from jarvis.sleep.gist_writer import GistWriter
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.wiki import WikiReader
from tests.fakes.owner import owner
from tests.sleep.conftest import ROOT

PAGES = [
    "AmbiguityWiki/wiki/concepts/knightian-uncertainty.md",
    "AmbiguityWiki/wiki/sources/Kay (2020), Radical Uncertainty.md",
]


@pytest.mark.sdk
async def test_two_real_pages_get_verified_gists(tmp_path: Path):
    config = JarvisConfig.load(ROOT / "config" / "jarvis.yaml")
    database = Database()
    await database.open(tmp_path / "jarvis.db")
    runs = SdkRunLog(database, config.time.timezone)
    bus = EventBus(asyncio.get_running_loop())
    gateway = ClaudeGateway(config.claude, config.budget, runs, bus)
    prompts = PromptLibrary(ROOT / "config" / "prompts", tmp_path / "run", owner(), "Jarvis")
    reader = WikiReader(
        config.paths.wiki_dir, lambda: ["AmbiguityWiki", "PoliticalRiskWiki"]
    )
    writer = GistWriter(gateway, prompts, config.sleep.gist_budget_usd)
    verifier = GistVerifier(
        SentenceCheck(gateway, prompts, config.sleep.check_budget_usd), writer
    )
    verified = []
    for path in PAGES:
        page = reader.read(path)
        draft = await writer.write(page, [], "sleep_light")
        gist = await verifier.verify(draft, page, "sleep_light")
        words = len((gist or draft).text.split())
        logger.info("Live gist of {} ({} words, verified {}):\n{}", path, words, gist is not None,
                    (gist or draft).text)
        verified.append((gist, words))
    rows = await database.run(
        lambda connection: connection.execute(
            "SELECT role, COUNT(*) AS n, SUM(cost_usd) AS cost FROM sdk_runs GROUP BY role"
        ).fetchall()
    )
    await database.close()
    logger.info("Live gist cost: {}", [tuple(row) for row in rows])
    assert all(gist is not None for gist, _ in verified)
    assert all(40 <= words <= 200 for _, words in verified)
