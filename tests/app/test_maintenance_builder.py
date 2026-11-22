import asyncio
from functools import partial
from types import SimpleNamespace

import pytest

from jarvis.app import maintenance_builder
from jarvis.app.maintenance_builder import MaintenanceBuilder
from jarvis.app.mind_builder import MindBuilder
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.character import Character
from jarvis.config import JarvisConfig
from tests.app.test_core_builder import opened


def names(jobs: dict) -> list[str]:
    return [
        job.func.__name__ if isinstance(job, partial) else job.__qualname__ for job in jobs.values()
    ]


async def test_the_tiers_hold_the_passes(config: JarvisConfig, monkeypatch: pytest.MonkeyPatch):
    runners: list[SimpleNamespace] = []

    class RecordingRunner:
        def __init__(self, config, bus, kv, jobs, now, weekly_at, ready):
            runners.append(SimpleNamespace(jobs=jobs, weekly_at=weekly_at))

    async def no_seed(self):
        """Does nothing."""

    monkeypatch.setattr(maintenance_builder, "MaintenanceRunner", RecordingRunner)
    monkeypatch.setattr(Character, "seed", no_seed)
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        parts.calibration = config.paths.data_dir / "turn_calibration.json"
        MaintenanceBuilder(config).build(parts)
        await asyncio.wait_for(parts.seeding, 5.0)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    jobs = runners[0].jobs
    assert [job.__qualname__ for _, job in jobs.end] == [
        "SleepAgent.ingest",
        "LessonsConsolidator.capture",
        "Character.appraise",
    ]
    assert names(jobs.light) == ["GistLightPass.run", "Lexicon.curate", "UsePass.run"]
    assert names(jobs.long) == ["MaintenanceJobs.drain_end", "GistLongPass.run"]
    assert list(jobs.daily) == [
        "drain_end",
        "day_summary",
        "lessons_nightly",
        "skills_learn",
        "identity",
        "lexicon_harvest",
        "character_duel",
        "character_accumulate",
        "character_export",
        "core",
        "night_pursue",
    ]
    assert (jobs.worker_jobs, jobs.day_jobs) == (
        frozenset({"night_pursue"}),
        frozenset({"day_summary"}),
    )
    assert names(jobs.daily) == [
        "MaintenanceJobs.drain_end",
        "DailyPass.run",
        "LessonsConsolidator.nightly",
        "LearnedSkills.learn",
        "IdentityPass.run",
        "Lexicon.harvest",
        "Character.duel",
        "Character.accumulate",
        "Character.export",
        "CorePass.run",
        "Night.pursue",
    ]
    assert jobs.long["drain_end"] == jobs.drain_end and jobs.daily["drain_end"] == jobs.drain_end
    assert names(jobs.weekly) == ["_after", "LessonsConsolidator.weekly"]
    assert jobs.weekly["character_weekly"].args[1].__qualname__ == "Character.weekly"
    assert runners[0].weekly_at == "Sun 05:00"


