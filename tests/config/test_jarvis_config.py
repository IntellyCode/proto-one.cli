from datetime import time
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from jarvis.config import ConfigError, JarvisConfig
from jarvis.config.claude_config import ClaudeConfig
from jarvis.config.paths_config import PROJECT
from jarvis.config.skills_config import SkillsConfig
from jarvis.config.tts_config import TtsConfig

DEFAULTS = Path(__file__).parents[2] / "config" / "jarvis.yaml"


def _shipped(section: str) -> dict:
    return yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))[section]


def test_access_holds_the_deny_list():
    assert JarvisConfig.load(DEFAULTS).access.deny_read[0] == "~/.ssh/**"


def test_load_resolves_every_path_against_the_project_folder(tmp_path, monkeypatch):
    override = tmp_path / "override.yaml"
    override.write_text("claude:\n  config_dir: data/claude\n")
    monkeypatch.chdir(tmp_path)
    config = JarvisConfig.load(DEFAULTS, override)
    paths = config.paths
    project = DEFAULTS.parents[1]
    assert (paths.data_dir, paths.models_dir, paths.config_dir) == (
        project / "data",
        project / "models",
        project / "config",
    )
    assert paths.wiki_dir == Path.home() / "Documents"
    assert config.claude.config_dir == project / "data" / "claude"
    assert config.lexicon.seed == project / "config" / "lexicon.yaml"


def test_override_changes_one_nested_value(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("claude:\n  roles:\n    summary: haiku\n")
    config = JarvisConfig.load(DEFAULTS, override)
    assert config.claude.roles == {
        "responder": "sonnet",
        "summary": "haiku",
        "memory": "sonnet",
        "exchange": "haiku",
        "probe": "haiku",
        "interpretation": "opus",
    }
    base = JarvisConfig.load(DEFAULTS).model_dump()
    base["claude"]["roles"]["summary"] = "haiku"
    assert config.model_dump() == base


def test_a_role_accepts_a_full_model_id(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("claude:\n  roles:\n    responder: claude-sonnet-5\n")
    assert JarvisConfig.load(DEFAULTS, override).claude.roles["responder"] == "claude-sonnet-5"


def test_a_role_refuses_an_unknown_name(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("claude:\n  roles:\n    responder: gpt-4\n")
    with pytest.raises(ConfigError):
        JarvisConfig.load(DEFAULTS, override)


def test_a_responder_thinking_outside_the_three_modes_is_refused(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("responder:\n  thinking: sometimes\n")
    with pytest.raises(ConfigError):
        JarvisConfig.load(DEFAULTS, override)


@pytest.mark.parametrize(
    "override",
    [
        "responder:\n  summary_budget_usd: 0\n",
        "usage:\n  probe_budget_usd: -1\n",
        "turns:\n  step_wait_s: 0\n",
    ],
)
def test_a_cap_at_or_below_zero_is_rejected(tmp_path, override):
    path = tmp_path / "override.yaml"
    path.write_text(override)
    with pytest.raises(ConfigError):
        JarvisConfig.load(DEFAULTS, path)


def test_the_step_wait_loads_from_the_defaults_and_an_override(tmp_path):
    assert JarvisConfig.load(DEFAULTS).turns.step_wait_s == 60.0
    override = tmp_path / "override.yaml"
    override.write_text("turns:\n  step_wait_s: 12\n")
    assert JarvisConfig.load(DEFAULTS, override).turns.step_wait_s == 12.0


def test_an_override_missing_keys_loads_with_the_defaults(tmp_path):
    override = tmp_path / "local.yaml"
    override.write_text("turns:\n  backchannel_ms: 50\nclaude:\n  request_retries: 5\n")
    config = JarvisConfig.load(DEFAULTS, override)
    assert (config.turns.backchannel_ms, config.turns.start_silence_s) == (50, 0.4)
    assert config.claude.request_retries == 5
    assert config.claude.permissions == "safe"


def test_an_override_that_is_a_list_raises_value_error(tmp_path):
    override = tmp_path / "local.yaml"
    override.write_text("- a\n")
    with pytest.raises(ValueError, match="mapping of settings"):
        JarvisConfig.load(DEFAULTS, override)


def test_a_claude_block_without_permissions_opens_safe():
    block = _shipped("claude")
    del block["permissions"]
    assert ClaudeConfig.model_validate(block).permissions == "safe"


def test_the_tts_block_names_the_voices_folder_and_the_jarvis_voice():
    tts = JarvisConfig.load(DEFAULTS).tts
    assert tts.voices_dir == (PROJECT / "config" / "voices").resolve()
    assert tts.qwen_voice == "jarvis"


def test_the_owner_plugin_dir_defaults_under_the_data_dir_and_moves_with_it():
    config = JarvisConfig.load(DEFAULTS, None)
    assert config.skills.owner_plugin_dir is None
    assert config.owner_plugin_dir == config.paths.data_dir / "plugin"
    assert config.owner_skills_dir == config.paths.data_dir / "plugin" / "skills"
    paths = config.paths.model_copy(update={"data_dir": PROJECT / "elsewhere"})
    moved = config.model_copy(update={"paths": paths})
    assert moved.owner_skills_dir == PROJECT / "elsewhere" / "plugin" / "skills"


def test_the_qwen_model_follows_the_size_setting():
    small = TtsConfig.model_validate({**_shipped("tts"), "qwen_size": "small"})
    large = TtsConfig.model_validate({**_shipped("tts"), "qwen_size": "large"})
    assert "0.6B" in str(small.qwen_model) and "1.7B" in str(large.qwen_model)


def test_owner_plugin_dir_defaults_to_none_and_accepts_a_folder_holding_skills(tmp_path):
    assert SkillsConfig.model_validate({"owner_plugin_dir": None}).owner_plugin_dir is None
    (tmp_path / "skills").mkdir()
    skills = {"owner_plugin_dir": tmp_path}
    assert SkillsConfig.model_validate(skills).owner_plugin_dir == tmp_path.resolve()


def test_an_owner_plugin_dir_without_a_skills_folder_is_refused_with_its_path(tmp_path):
    for plugin in (tmp_path / "gone", tmp_path):
        with pytest.raises(ValidationError, match=str(plugin)):
            SkillsConfig.model_validate({"owner_plugin_dir": plugin})


def _load(tmp_path, body):
    override = tmp_path / "override.yaml"
    override.write_text(body)
    return JarvisConfig.load(DEFAULTS, override)


def test_an_owner_plugin_dir_inside_the_data_dir_is_refused(tmp_path):
    data = tmp_path / "data"
    (data / "plugin" / "skills").mkdir(parents=True)
    (data / "skills").mkdir()
    for inside in (data, data / "plugin"):
        body = f"paths:\n  data_dir: {data}\nskills:\n  owner_plugin_dir: {inside}\n"
        with pytest.raises(ConfigError, match="must be separate"):
            _load(tmp_path, body)


def test_an_owner_plugin_dir_holding_the_data_dir_is_refused(tmp_path):
    data = tmp_path / "plugin" / "data"
    data.mkdir(parents=True)
    (tmp_path / "plugin" / "skills").mkdir()
    (data / "skills").mkdir()
    for plugin in (tmp_path / "plugin", data):
        body = f"paths:\n  data_dir: {data}\nskills:\n  owner_plugin_dir: {plugin}\n"
        with pytest.raises(ConfigError, match="must be separate"):
            _load(tmp_path, body)


def test_an_owner_plugin_dir_beside_the_data_dir_loads(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "plugins" / "skills").mkdir(parents=True)
    data, plugins = tmp_path / "data", tmp_path / "plugins"
    body = f"paths:\n  data_dir: {data}\nskills:\n  owner_plugin_dir: {plugins}\n"
    config = _load(tmp_path, body)
    assert config.skills.owner_plugin_dir == tmp_path.resolve() / "plugins"


def test_agent_sessions_take_their_model_from_the_agents_section():
    config = JarvisConfig.load(DEFAULTS, None)
    assert "agent" not in config.claude.roles
    assert config.agents.model == "sonnet"


def test_interpretation_ships_switched_off():
    interpretation = JarvisConfig.load(DEFAULTS).experimental.interpretation
    assert not interpretation.enabled
    assert (interpretation.at, interpretation.max_running) == (time(22), 4)


@pytest.mark.parametrize(
    "written, at", [('"22:00"', time(22)), ("22:00", time(22)), ("07:30", time(7, 30))]
)
def test_the_interpretation_time_reads_quoted_and_unquoted(tmp_path, written, at):
    override = tmp_path / "override.yaml"
    override.write_text(f"experimental:\n  interpretation:\n    at: {written}\n")
    assert JarvisConfig.load(DEFAULTS, override).experimental.interpretation.at == at


@pytest.mark.parametrize("written", ["25:00", "-60", '"evening"'])
def test_an_interpretation_time_outside_the_day_is_refused(tmp_path, written):
    override = tmp_path / "override.yaml"
    override.write_text(f"experimental:\n  interpretation:\n    at: {written}\n")
    with pytest.raises(ConfigError, match="experimental.interpretation.at"):
        JarvisConfig.load(DEFAULTS, override)
