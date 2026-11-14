import asyncio
import os
from functools import partial
from types import SimpleNamespace

import pytest

from jarvis.app import maintenance_builder
from jarvis.app.maintenance_builder import MaintenanceBuilder
from jarvis.app.mind_builder import MindBuilder
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.character import Character
from jarvis.config import JarvisConfig
from jarvis.heartbeat.curiosity import Curiosity
from jarvis.heartbeat.document_picker import DocumentPicker
from jarvis.heartbeat.steer_picker import SteerPicker
from tests.app.test_core_builder import opened


def names(jobs: list) -> list[str]:
    return [job.func.__name__ if isinstance(job, partial) else job.__qualname__ for job in jobs]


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
    assert names(jobs.daily) == [
        "MaintenanceJobs.drain_end",
        "DailyPass.run",
        "LessonsConsolidator.nightly",
        "TurnCalibrator.run",
        "MaintenanceJobs.retire_guests",
        "IdentityPass.run",
        "Lexicon.harvest",
        "Character.duel",
        "Character.accumulate",
        "Character.export",
        "CorePass.run",
        "Night.pursue",
    ]
    assert jobs.long[0] == jobs.drain_end and jobs.daily[0] == jobs.drain_end
    assert names(jobs.weekly) == ["_after", "LessonsConsolidator.weekly"]
    assert jobs.weekly[0].args[1].__qualname__ == "Character.weekly"
    assert runners[0].weekly_at == "Sun 05:00"


async def test_the_heartbeat_reads_through_curiosity(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        parts.controller = SimpleNamespace()
        heartbeat = MaintenanceBuilder(config).heartbeat(parts)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert isinstance(heartbeat._curiosity, Curiosity)
    assert isinstance(heartbeat._curiosity._steering._documents, DocumentPicker)
    assert (
        os.path.realpath(config.paths.data_dir)
        in heartbeat._curiosity._steering._documents._leave_out
    )
    assert heartbeat._curiosity._paused() is False
    parts.reading.set(True, 0.0)
    assert heartbeat._curiosity._paused() is True


async def test_the_heartbeat_curiosity_steers_through_the_steer_picker(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        parts.controller = SimpleNamespace()
        heartbeat = MaintenanceBuilder(config).heartbeat(parts)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert isinstance(heartbeat._curiosity._steering, SteerPicker)
    assert heartbeat._curiosity._steers is parts.steers


async def test_the_tick_carries_the_file_search_and_memories(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        parts.controller = SimpleNamespace()
        heartbeat = MaintenanceBuilder(config).heartbeat(parts)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert heartbeat._tick._search is parts.file_search
    assert heartbeat._tick._memories is parts.memory.memories
