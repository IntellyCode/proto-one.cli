import pytest

from jarvis.app.mind_builder import MindBuilder
from jarvis.app.tools_builder import ToolsBuilder
from jarvis.config import JarvisConfig
from tests.app.test_core_builder import opened


async def mind_tools(config: JarvisConfig, monkeypatch: pytest.MonkeyPatch) -> set[str]:
    parts = await opened(config, monkeypatch)
    try:
        ToolsBuilder(config).build(parts)
        MindBuilder(config, False).build(parts)
        assert (parts.listening, parts.transcription) == (None, None)
        return set(parts.brain.tools.names)
    finally:
        await parts.memory.close()


async def test_a_text_mode_mind_holds_self_and_intention_tools_and_no_mute(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    names = await mind_tools(config, monkeypatch)
    assert {
        "reload",
        "shut_down",
        "hold_intention",
        "list_intentions",
        "drop_intention",
        "off_record",
        "lexicon_correct",
        "agent_start",
        "agent_read",
        "agent_answer",
    } <= names
    assert "mute" not in names


async def test_the_mind_holds_every_mac_tool_of_the_apps_switched_on(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    switched = config.model_copy(
        update={
            "automation": config.automation.model_copy(
                update={"mail": True, "music": True, "spotify": True}
            )
        }
    )
    names = await mind_tools(switched, monkeypatch)
    assert {
        "music_control",
        "music_now_playing",
        "spotify_control",
        "spotify_now_playing",
        "mail_unread",
        "mail_read",
    } <= names


async def test_the_mind_holds_the_session_tools_when_enabled(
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
    names = await mind_tools(switched, monkeypatch)
    assert {"list_sessions", "read_session", "message_session", "interrupt_session"} <= names


@pytest.mark.parametrize("permissions", ["safe", "auto"])
async def test_the_agents_write_roots_follow_the_permission_setting(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch, permissions: str
):
    switched = config.model_copy(
        update={"claude": config.claude.model_copy(update={"permissions": permissions})}
    )
    parts = await opened(switched, monkeypatch)
    try:
        ToolsBuilder(switched).build(parts)
        MindBuilder(switched, False).build(parts)
        roots = parts.agents._opener._write_roots
    finally:
        await parts.memory.close()
    assert roots == ([config.paths.wiki_dir] if permissions == "auto" else [])
