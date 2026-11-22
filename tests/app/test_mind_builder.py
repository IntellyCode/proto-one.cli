import pytest

from jarvis.app.mind_builder import MindBuilder
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.config import JarvisConfig
from jarvis.skills.learned_skills import LearnedSkills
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


async def test_the_mind_holds_the_mac_quick_tools_and_the_gate(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    switched = config.model_copy(
        update={
            "automation": config.automation.model_copy(
                update={"mail": True, "music": True, "spotify": True}
            )
        }
    )
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(switched).build(parts)
        MindBuilder(switched, False).build(parts)
        names = set(parts.brain.tools.names)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert {
        "confirm_action",
        "drop_action",
        "music_control",
        "music_now_playing",
        "spotify_control",
        "spotify_now_playing",
        "mail_unread",
        "mail_read",
    } <= names


async def test_the_mind_holds_the_panel_tools(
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
    assert {"reopen_panel", "close_panel"} <= names


async def test_the_mind_holds_the_learned_skills_and_their_tools(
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
    assert isinstance(parts.learned_skills, LearnedSkills)
    assert {"skills", "retire_skill", "restore_skill"} <= names


async def test_system_1_sends_to_sessions_and_system_2_reads_them_when_enabled(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch, tmp_path
):
    switched = config.model_copy(
        update={
            "sessions": config.sessions.model_copy(
                update={
                    "enabled": True,
                    "registry_dir": tmp_path / "registry",
                    "projects_dir": tmp_path / "projects",
                }
            )
        }
    )
    parts = await opened(config, monkeypatch)
    try:
        WorkerBuilder(switched).build(parts)
        MindBuilder(switched, False).build(parts)
        mind = set(parts.brain.tools.names)
        reflection = set(parts.reflector._session._tools.names)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    reads = {"list_sessions", "read_session"}
    sends = {"message_session", "interrupt_session"}
    assert reads | sends <= mind
    assert reads <= reflection
    assert not sends & reflection
