from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from jarvis.config import JarvisConfig
from jarvis.config.claude_config import ClaudeConfig
from jarvis.config.listen_config import ListenConfig
from jarvis.config.paths_config import PROJECT
from jarvis.config.skills_config import SkillsConfig
from jarvis.config.tts_config import TtsConfig

DEFAULTS = Path(__file__).parents[2] / "config" / "jarvis.yaml"

EXPECTED = {
    "paths": {
        "data_dir": PROJECT / "data",
        "models_dir": PROJECT / "models",
        "config_dir": PROJECT / "config",
        "wiki_dir": Path.home() / "Documents",
    },
    "access": {
        "deny_read": [
            "~/.ssh/**",
            "~/.aws/**",
            "~/.gnupg/**",
            "~/Library/Keychains/**",
            "**/.env",
            "**/.env.*",
            "~/.netrc",
            "~/.config/gh/**",
            "~/.docker/config.json",
            "~/.zshrc",
            "~/.bashrc",
            "~/.bash_profile",
            "~/.zprofile",
        ],
    },
    "claude": {
        "config_dir": None,
        "permissions": "safe",
        "request_timeout_s": 5,
        "request_retries": 1,
        "tool_timeout_s": 60,
        "roles": {
            "responder": "sonnet",
            "summary": "sonnet",
            "memory": "sonnet",
            "exchange": "haiku",
            "probe": "haiku",
        },
    },
    "audio": {
        "input_device": None,
        "vad_start": 0.7,
        "vad_stop": 0.5,
        "pre_roll_ms": 300,
        "stt_engine": "parakeet",
        "stt_chunk_s": 1.0,
        "stt_context": (256, 256),
        "partial_tail_words": 50,
        "final_window_s": 30.0,
        "final_overlap_s": 2.0,
        "mute_tail_ms": 300,
        "echo_cancel": True,
        "echo_dump": False,
        "echo_dump_keep": 100,
        "utterance_dump": False,
        "utterance_dump_keep": 500,
        "noise_suppression": False,
        "stream_latency": None,
        "floor_window_s": 10.0,
        "floor_percentile": 50,
        "segment_level_percentile": 90,
        "foreground_margin_db": 10.0,
        "min_speech_dbfs": -55.0,
        "barge_in_ms": 300,
        "unsure_confidence": 0.5,
    },
    "personality": {"preset": "jarvis"},
    "listen": {
        "idle_s": 300,
        "name": "Jarvis",
        "wake_threshold": 0.5,
        "name_confidence": 0.5,
        "sentence_gap_ms": 400,
        "wake_preroll_ms": 300,
        "wake_window_s": 20.0,
        "wake_back_s": 10.0,
        "preroll_s": 0.5,
        "muted_pause_s": 1.0,
        "muted_window_s": 120.0,
        "wake_sound": None,
        "wake_sound_gain_db": 0,
        "off_sound": "derived",
        "transcription_sound": True,
    },
    "tts": {
        "engine": "pocket",
        "voice": "stuart_bell",
        "output_device": None,
        "blocksize": 480,
        "frames_after_eos": 2,
        "pocket_volume_db": 12.0,
        "qwen_volume_db": 0.0,
        "qwen_size": "small",
        "qwen_small_model": (
            PROJECT / "models/models--mlx-community--Qwen3-TTS-12Hz-0.6B-Base-8bit/snapshots"
            "/50f45ef0047cde7e84c2ef04326acb8ada2436a7"
        ).resolve(),
        "qwen_large_model": (
            PROJECT / "models/models--mlx-community--Qwen3-TTS-12Hz-1.7B-Base-8bit/snapshots"
            "/e7dd0585652209fa0d7783659aad4e8a324de11c"
        ).resolve(),
        "voices_dir": (PROJECT / "config" / "voices").resolve(),
        "qwen_voice": "jarvis",
        "qwen_streaming_interval_s": 0.32,
        "qwen_lead_ms": 300,
    },
    "speech": {
        "paragraph_pause_s": 1.0,
        "paragraph_pause_sd_s": 0.15,
        "pocket_chars_per_s": 15.5,
        "qwen_chars_per_s": 14.0,
        "speak_queue_s": 30.0,
    },
    "turns": {
        "start_silence_s": 0.4,
        "transcript_lead_s": 0.15,
        "silent_close_s": 8.0,
        "commit_silence_s": 1.0,
        "tick_ms": 100,
        "backchannel_ms": 800,
        "backchannel_settle_ms": 500,
        "loop_stall_s": 5.0,
        "step_wait_s": 60.0,
    },
    "reflex": {
        "enabled": False,
        "gate_threshold": 0.928,
        "class_threshold": 0.4,
        "long_words": 30,
    },
    "responder": {
        "effort": "medium",
        "connection_line": [
            "I'm having trouble reaching Claude, {owner}. I'll try again in a moment.",
            "The connection dropped, {owner}. Ask me again when it's back.",
        ],
        "thinking": "adaptive",
        "warm_at_start": True,
        "read_files": True,
        "tool_search": True,
        "always_loaded": [
            "speak",
            "mute",
            "chime",
            "reload",
            "lexicon_correct",
            "hold_intention",
            "drop_intention",
            "recall_thread",
            "safari_tabs",
            "safari_read",
            "safari_find",
            "safari_links",
            "safari_bookmarks",
            "safari_open",
            "safari_navigate",
            "safari_scroll",
            "safari_click",
            "safari_fill",
            "safari_submit",
            "safari_upload",
            "safari_close_tab",
            "safari_js",
        ],
        "mcp_servers": {},
        "carry_verbatim": 128000,
        "handover_at": 500000,
        "force_at": 800000,
        "context_window": 1000000,
        "summary_budget_usd": 20.0,
        "exchange_budget_usd": 0.10,
    },
    "automation": {
        "chrome": False,
        "chrome_bundle": "com.google.Chrome",
        "chrome_ready_s": 20.0,
        "calendar": False,
        "eventkit_timeout_s": 10.0,
        "mail": False,
        "mail_timeout_s": 480.0,
        "mail_guard": 40000,
        "mail_search_days": 90,
        "mail_search_box_s": 15.0,
        "music": False,
        "spotify": False,
        "safari": False,
        "whatsapp": False,
        "books": False,
        "books_guard": 40000,
        "books_download_s": 120.0,
        "iwork": False,
        "iwork_guard": 40000,
        "iwork_timeout_s": 120.0,
        "screen": False,
        "terminal": False,
        "terminal_read_chars": 20000,
        "osa_timeout_s": 15.0,
        "library_timeout_s": 60.0,
        "poll_s": 0.25,
    },
    "memory": {"embed_model": "mlx-community/embeddinggemma-300m-bf16"},
    "memory_file": {
        "enabled": True,
        "shutdown_timeout_s": 300,
        "max_chars": 160000,
        "max_turns": 2000,
        "budget_usd": 1.0,
    },
    "lexicon": {
        "enabled": True,
        "seed": PROJECT / "config" / "lexicon.yaml",
        "max_window": 3,
        "min_chars": 4,
        "threshold": 0.30,
        "common_threshold": 0.12,
        "max_spelling": 0.50,
        "margin": 0.04,
        "w_spell": 0.55,
        "w_sound": 0.45,
        "same_first_sound": True,
    },
    "skills": {"owner_plugin_dir": None},
    "agents": {
        "max_running": 16,
        "keep_s": 600.0,
        "model": "sonnet",
        "effort": "medium",
        "tool_search": True,
        "read_count": 5,
        "read_max": 30,
        "read_chars": 2000,
    },
    "sessions": {
        "enabled": True,
        "registry_dir": Path.home() / ".claude" / "sessions",
        "projects_dir": Path.home() / ".claude" / "projects",
        "resync_s": 60.0,
        "start_wait_s": 3.0,
        "read_max": 10,
    },
    "usage": {
        "pause_line_until": (
            "You've hit the Claude usage limit, {owner}. I'll start again after {when}."
        ),
        "pause_line_unknown": (
            "Claude usage is spent, {owner}. I'll keep checking and start again when it returns."
        ),
        "probe_min_interval_s": 600,
        "probe_max_interval_s": 3600,
        "probe_grace_s": 60.0,
        "probe_timeout_s": 120.0,
        "probe_budget_usd": 0.01,
    },
    "ui": {
        "show_partials": True,
        "status_line": True,
        "mode": "plate",
        "fps": 15,
        "color_system": "auto",
        "global_keys": {
            "interrupt": "option+cmd+grave",
            "mute": "ctrl+cmd+m",
        },
        "typed_as_spoken": False,
    },
    "time": {"timezone": None},
    "logging": {
        "debug": False,
        "keep_days": 14,
        "max_total_mb": 2048,
        "file_mb": 50,
        "heartbeat_min": 15,
    },
}


def test_load_returns_defaults():
    assert JarvisConfig.load(DEFAULTS).model_dump() == EXPECTED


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
    assert paths.wiki_dir == EXPECTED["paths"]["wiki_dir"]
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
    }
    claude = {**EXPECTED["claude"], "roles": config.claude.roles}
    assert config.model_dump() == {**EXPECTED, "claude": claude}


def test_a_role_accepts_a_full_model_id(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("claude:\n  roles:\n    responder: claude-sonnet-5\n")
    assert JarvisConfig.load(DEFAULTS, override).claude.roles["responder"] == "claude-sonnet-5"


def test_a_role_refuses_an_unknown_name(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("claude:\n  roles:\n    responder: gpt-4\n")
    with pytest.raises(ValidationError):
        JarvisConfig.load(DEFAULTS, override)


def test_a_responder_thinking_outside_the_three_modes_is_refused(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("responder:\n  thinking: sometimes\n")
    with pytest.raises(ValidationError):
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
    with pytest.raises(ValidationError):
        JarvisConfig.load(DEFAULTS, path)


def test_an_override_that_still_holds_a_budget_section_loads(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("budget:\n  daily_usd:\n    summary: 20.0\n")
    assert JarvisConfig.load(DEFAULTS, override) == JarvisConfig.load(DEFAULTS)


def test_the_step_wait_loads_from_the_defaults_and_an_override(tmp_path):
    assert JarvisConfig.load(DEFAULTS).turns.step_wait_s == 60.0
    override = tmp_path / "override.yaml"
    override.write_text("turns:\n  step_wait_s: 12\n")
    assert JarvisConfig.load(DEFAULTS, override).turns.step_wait_s == 12.0


def test_a_muted_window_at_or_below_wake_back_is_refused():
    with pytest.raises(ValidationError):
        ListenConfig(**{**EXPECTED["listen"], "muted_window_s": 10.0, "wake_back_s": 10.0})


def _fields_missing_from(model: type[BaseModel], data: dict, prefix: str = "") -> list[str]:
    missing = []
    for name, field in model.model_fields.items():
        path = f"{prefix}{name}"
        if name not in data:
            missing.append(path)
        elif isinstance(field.annotation, type) and issubclass(field.annotation, BaseModel):
            missing += _fields_missing_from(field.annotation, data[name], f"{path}.")
    return missing


def test_every_model_field_has_a_value_in_the_defaults_file():
    data = yaml.safe_load(DEFAULTS.read_text())
    assert _fields_missing_from(JarvisConfig, data) == []


def test_an_override_missing_keys_loads_with_the_defaults(tmp_path):
    override = tmp_path / "local.yaml"
    override.write_text("turns:\n  tick_ms: 50\nclaude:\n  request_retries: 5\n")
    config = JarvisConfig.load(DEFAULTS, override)
    assert (config.turns.tick_ms, config.turns.start_silence_s) == (50, 0.4)
    assert config.claude.request_retries == 5
    assert config.claude.permissions == EXPECTED["claude"]["permissions"]
    assert config.claude.permissions == "safe"


def test_an_override_that_is_a_list_raises_value_error(tmp_path):
    override = tmp_path / "local.yaml"
    override.write_text("- a\n")
    with pytest.raises(ValueError, match="mapping of settings"):
        JarvisConfig.load(DEFAULTS, override)


def test_a_claude_block_without_permissions_opens_safe():
    block = {key: value for key, value in EXPECTED["claude"].items() if key != "permissions"}
    assert ClaudeConfig.model_validate(block).permissions == "safe"


def test_the_tts_block_size_is_at_least_the_ramp():
    assert TtsConfig.model_validate({**EXPECTED["tts"], "blocksize": 48}).blocksize == 48
    with pytest.raises(ValidationError):
        TtsConfig.model_validate({**EXPECTED["tts"], "blocksize": 47})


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
    small = TtsConfig.model_validate({**EXPECTED["tts"], "qwen_size": "small"})
    large = TtsConfig.model_validate({**EXPECTED["tts"], "qwen_size": "large"})
    assert small.qwen_model == EXPECTED["tts"]["qwen_small_model"]
    assert large.qwen_model == EXPECTED["tts"]["qwen_large_model"]


def test_owner_plugin_dir_defaults_to_none_and_accepts_a_folder_holding_skills(tmp_path):
    assert SkillsConfig.model_validate(EXPECTED["skills"]).owner_plugin_dir is None
    (tmp_path / "skills").mkdir()
    skills = {**EXPECTED["skills"], "owner_plugin_dir": tmp_path}
    assert SkillsConfig.model_validate(skills).owner_plugin_dir == tmp_path.resolve()


def test_an_owner_plugin_dir_without_a_skills_folder_is_refused_with_its_path(tmp_path):
    for plugin in (tmp_path / "gone", tmp_path):
        with pytest.raises(ValidationError, match=str(plugin)):
            SkillsConfig.model_validate({**EXPECTED["skills"], "owner_plugin_dir": plugin})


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
        with pytest.raises(ValidationError, match="must be separate"):
            _load(tmp_path, body)


def test_an_owner_plugin_dir_holding_the_data_dir_is_refused(tmp_path):
    data = tmp_path / "plugin" / "data"
    data.mkdir(parents=True)
    (tmp_path / "plugin" / "skills").mkdir()
    (data / "skills").mkdir()
    for plugin in (tmp_path / "plugin", data):
        body = f"paths:\n  data_dir: {data}\nskills:\n  owner_plugin_dir: {plugin}\n"
        with pytest.raises(ValidationError, match="must be separate"):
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
