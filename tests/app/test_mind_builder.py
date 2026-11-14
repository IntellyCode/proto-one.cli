import pytest

from jarvis.app.mind_builder import MindBuilder
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.config import JarvisConfig
from jarvis.heartbeat.steers import Steers
from tests.app.test_core_builder import opened


async def test_a_text_mode_mind_holds_the_mind_s_tools_without_gate_or_camera(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        names = set(parts.brain.tools.names)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert (parts.listening, parts.vision) == (None, None)
    assert {"recall_about", "off_record", "sleep_on", "briefing", "waiting_thoughts"} <= names
    assert "mute" not in names


async def test_the_mind_serves_the_night_tools(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        names = set(parts.brain.tools.names)
        assert isinstance(parts.steers, Steers)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    tools = {
        "shut_down",
        "direct_curiosity",
        "pause_reading",
        "curiosity_state",
        "find_files",
        "list_folder",
    }
    assert tools <= names


async def test_system_2_carries_find_files(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        names = set(parts.reflector._session._tools.names)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert {"find_files", "list_folder"} <= names
