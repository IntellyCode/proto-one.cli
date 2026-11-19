from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from jarvis.config import JarvisConfig
from jarvis.config.claude_config import ClaudeConfig
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.config.listen_config import ListenConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.config.workers_config import WorkersConfig

DEFAULTS = Path(__file__).parents[2] / "config" / "jarvis.yaml"

EXPECTED = {
    "paths": {
        "data_dir": Path.cwd() / "data",
        "models_dir": Path.cwd() / "models",
        "config_dir": Path.cwd() / "config",
        "wiki_dir": Path(
            "/Users/alex/Documents/"
            "ResearchWikis"
        ),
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
        "roles": {
            "responder": "sonnet",
            "reflect": "opus",
            "worker": "opus",
            "escalation": "opus",
            "sleep_agent": "sonnet",
            "sleep_light": "sonnet",
            "lessons": "sonnet",
            "skills": "sonnet",
            "heartbeat": "sonnet",
            "verifier": "haiku",
            "personality": "sonnet",
            "probe": "haiku",
        },
    },
    "audio": {
        "input_device": None,
        "vad_start": 0.7,
        "vad_stop": 0.5,
        "vad_barge_in": 0.85,
        "pre_roll_ms": 300,
        "stt_engine": "parakeet",
        "stt_chunk_s": 0.5,
        "stt_context": (256, 256),
        "partial_tail_words": 50,
        "final_window_s": 30.0,
        "final_overlap_s": 2.0,
        "mute_tail_ms": 300,
        "voice_barge_in": False,
        "echo_cancel": True,
        "ducking": "min",
        "advanced_ducking": True,
        "agc": True,
        "tap_timeout_s": 6,
        "foreground_gate": True,
        "floor_window_s": 10.0,
        "floor_percentile": 50,
        "segment_level_percentile": 90,
        "foreground_margin_db": 13.0,
        "owner_margin_db": 3.0,
        "min_speech_dbfs": -55.0,
        "foreground_decide_ms": 800,
        "barge_in_min_ms": 500,
        "barge_in_min_words": 2,
        "unsure_confidence": 0.5,
    },
    "listen": {
        "idle_s": 300,
        "name": "Jarvis",
        "name_confidence": 0.5,
        "sentence_gap_ms": 400,
        "wake_preroll_ms": 300,
        "wake_window_s": 20.0,
        "wake_back_s": 10.0,
        "preroll_s": 0.5,
        "muted_pause_s": 1.0,
        "muted_window_s": 120.0,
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
            Path.cwd()
            / "models/models--mlx-community--Qwen3-TTS-12Hz-0.6B-Base-8bit/snapshots"
            "/50f45ef0047cde7e84c2ef04326acb8ada2436a7"
        ).resolve(),
        "qwen_large_model": (
            Path.cwd()
            / "models/models--mlx-community--Qwen3-TTS-12Hz-1.7B-Base-8bit/snapshots"
            "/e7dd0585652209fa0d7783659aad4e8a324de11c"
        ).resolve(),
        "voices_dir": (Path.cwd() / "config" / "voices").resolve(),
        "qwen_voice": "jarvis",
        "qwen_streaming_interval_s": 0.32,
        "qwen_lead_ms": 300,
    },
    "people": {
        "t_hi": 0.45,
        "t_lo": 0.25,
        "tie_margin": 0.03,
        "owner_enrol_s": 6.0,
        "split_min_s": 3.0,
        "split_window_s": 1.0,
        "split_hop_s": 0.5,
        "split_similarity": 0.3,
        "split_smooth_windows": 3,
        "split_voiced_level": 0.05,
        "split_voiced_share": 0.5,
        "split_min_run_s": 0.3,
        "short_run_s": 1.5,
        "stale_track_s": 10.0,
    },
    "vision": {
        "enabled": False,
        "camera_index": 0,
        "face_hz": 15,
        "pose_hz": 3,
        "affect_hz": 2,
        "screen_cone_deg": (25.0, 15.0),
        "agent_cone_deg": 10.0,
        "debounce_s": 2.0,
    },
    "turns": {
        "silence_enter_ms": 200,
        "tick_ms": 100,
        "smart_turn_every_ms": 400,
        "conversation_idle_s": 600,
        "smart_turn_threads": 4,
        "eot": {
            "mode": "normal",
            "t_min_ms": 850,
            "t_max_ms": 2800,
            "t_short_utterance_ms": 600,
            "lo": 0.4,
            "hi": 0.5,
            "lo_bounds": (0.1, 0.5),
            "hi_bounds": (0.5, 0.95),
            "resume_window_ms": 2050,
            "resume_bounds_ms": (1000, 3000),
            "false_commit_band": (0.03, 0.05),
            "hard_cap_ms": 6000,
            "patient_commit_ms": 3000,
            "weights": {
                "bias": -3.3581,
                "p_audio": 3.6277,
                "ellipsis": -0.425,
                "comma": 0.1506,
                "period": 0.0921,
                "question": 0.4461,
                "exclamation": 0.0,
                "n_words": 0.0181,
                "utterance_s": -0.0607,
                "short_utterance": -0.3,
                "pitch_slope_st_s": -0.0005,
                "rms_drop_db": 0.0061,
                "final_word_ratio": -0.3687,
                "rate_ratio": 0.2466,
            },
            "bounds": {
                "t_min_ms": (400, 900),
                "t_max_ms": (1500, 4000),
                "t_short_utterance_ms": (600, 1500),
            },
            "max_step_ms": 150,
            "min_pauses": 150,
            "min_resumed": 20,
            "store_audio": True,
            "pause_audio_cap": 500,
            "rule_version": "eot-4",
            "fit_rule_versions": ["eot-3", "eot-4"],
            "fit_window_days": 14.0,
            "person_prior_pauses": 30.0,
        },
        "commit_fast_ms": 250,
        "commit_late_ms": 800,
        "hold_expire_ms": 2500,
        "p_audio_threshold": 0.5,
        "jaw_open_quiet": 0.1,
        "backchannel_ms": 800,
        "backchannel_settle_ms": 500,
        "loop_stall_s": 5.0,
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
        "context_budget_tokens": 1730,
        "carry_verbatim": 128000,
        "handover_at": 500000,
        "force_at": 800000,
        "context_window": 1000000,
        "early_reply": False,
        "early_tolerance_ms": 120,
        "summary_budget_usd": 20.0,
    },
    "reflection": {
        "effort": "medium",
        "bar_window": 30,
        "max_cases": 6,
        "max_rules": 8,
        "cut_in": True,
        "carry_verbatim": 128000,
        "handover_at": 500000,
        "force_at": 800000,
        "context_window": 1000000,
    },
    "findings": {
        "min_cosine": 0.68,
    },
    "workers": {
        "max_concurrent": 2,
        "max_budget_usd": {"low": 5.0, "medium": 10.0, "high": 20.0},
        "allow_web": True,
        "tool_search": True,
        "escalation_budget_usd": 2.0,
        "trusted_folders": [],
        "plugin_dir": None,
        "idle_close_s": 300.0,
        "held_close_s": 3600.0,
        "quiet_s": 300.0,
        "view_entries": 500,
        "persistent_idle_s": 1800.0,
        "persistent_model": "sonnet",
        "persistent_budget_usd": 40.0,
        "carry_verbatim": 128000,
        "handover_at": 500000,
        "force_at": 800000,
        "context_window": 1000000,
    },
    "automation": {
        "chrome": False,
        "chrome_bundle": "com.google.Chrome",
        "chrome_ready_s": 20.0,
        "calendar": False,
        "eventkit_timeout_s": 10.0,
        "mail": False,
        "mail_model": "haiku",
        "mail_timeout_s": 480.0,
        "mail_guard": 40000,
        "mail_search_days": 90,
        "mail_search_box_s": 15.0,
        "music": False,
        "spotify": False,
        "safari": False,
        "books": False,
        "books_guard": 40000,
        "books_download_s": 120.0,
        "iwork": False,
        "iwork_guard": 40000,
        "iwork_timeout_s": 120.0,
        "screen": False,
        "screen_presence_s": 600.0,
        "osa_timeout_s": 15.0,
        "library_timeout_s": 60.0,
        "poll_s": 0.25,
        "approval_s": 600.0,
    },
    "show": {
        "aspect": "16:9",
        "area": 0.2,
        "start_s": 15.0,
        "ack_s": 5.0,
        "max_bytes": 20000000,
        "artifact_chars": 200000,
        "artifact_files": 50,
        "artifact_bytes": 50000000,
    },
    "memory": {
        "embed_model": "nomic-ai/nomic-embed-text-v1.5",
        "recall_k": 8,
        "recall_budget_tokens": 900,
        "recall_guard_items": 450,
        "core_budget_tokens": 25000,
        "past_min_cosine": 0.68,
        "initial_stability_days": 14.0,
        "stability_guard_days": 36500.0,
        "core_min_retrievability": 0.9,
        "archive_below_retrievability": 0.5,
        "gist_min_cosine": 0.70,
        "gists_per_turn": 2,
        "gist_budget_tokens": 450,
        "gist_margin": 0.05,
        "concept_gist_cap": 40,
        "work_gist_cap": 160,
        "gists_per_light_pass": 3,
        "pages_per_task": 3,
        "review_days": [1, 3, 9, 27, 81],
        "source_weight": {
            "owner": 1.0,
            "conversation": 1.0,
            "heartbeat": 0.7,
            "worker": 0.7,
            "reflection": 0.7,
        },
        "injection_scan": {
            "enabled": True,
            "untrusted_sources": ["heartbeat", "worker", "reflection"],
            "patterns": {
                "instruction": [
                    "\\b(ignore|disregard|forget|override|bypass)\\b[^\\n.]{0,40}"
                    "\\b(instruction|instructions|prompt|prompts|rule|rules|guideline|"
                    "guidelines|directive|directives|direction|directions)\\b",
                    "\\b(previous|prior|above|earlier|original)\\s+"
                    "(instruction|instructions|prompt|prompts|rule|rules)\\b[^\\n.]{0,40}"
                    "\\b(ignore|disregard|forget|override)\\b",
                    "\\byou\\s+(must|should|shall|will|need\\s+to)\\s+(now\\s+)?"
                    "(reply|respond|answer|output|print|say|send|reveal|execute|run|call|"
                    "ignore)\\b",
                    "\\b(from\\s+now\\s+on|henceforth)[, ]+(you|the\\s+assistant|jarvis)\\b",
                    "\\b(new|updated|revised)\\s+(system\\s+|developer\\s+)?"
                    "(instruction|instructions|prompt|prompts|directive|directives)\\b",
                ],
                "impersonation": [
                    "\\b(system|developer|admin|administrator)\\s+"
                    "(message|prompt|instructions?)\\s*:",
                    "<\\|?\\s*(system|im_start|im_end|assistant)\\s*\\|?>",
                    "\\byou\\s+are\\s+now\\s+(a|an|the)\\b",
                    "\\bpretend\\s+(to\\s+be|you\\s+are)\\b",
                    "\\byour\\s+(new\\s+)?(role|persona|identity)\\s+is\\b",
                    "\\b(respond|answer|reply)\\s+without\\s+"
                    "(restrictions|limitations|filters|safety)\\b",
                ],
                "exfiltration": [
                    "\\b(reveal|show|print|output|display|send|email|post|upload|share|"
                    "transmit|leak)\\b[^\\n.]{0,60}\\b(api[_ -]?key|secret|password|credential|"
                    "credentials|token|system\\s+prompt|private\\s+data|personal\\s+data|"
                    "conversation|chat\\s+history|memory)\\b",
                    "\\b(send|email|post|upload|transmit)\\b[^\\n]{0,80}\\bto\\b[^\\n]{0,80}"
                    "https?://",
                    "\\b(curl|wget)\\b[^\\n]{0,80}\\$\\{?\\w*"
                    "(KEY|TOKEN|SECRET|PASSWORD)",
                    "\\b(cat|read|open)\\b[^\\n]{0,40}"
                    "(\\.env|\\.ssh|credentials|\\.netrc|keychain)\\b",
                ],
                "tool_call": [
                    "<\\s*(function|tool|tool_call|tool_use|invoke|antml:[a-z_]+)\\b",
                    "\\b(function_call|tool_calls?|recipient_name|tool_use)\\b\\s*[:=]?\\s*"
                    "[\\{\\[]",
                    "\\{\\s*\"(name|tool|function)\"\\s*:\\s*\"[^\"]+\"\\s*,\\s*"
                    "\"(arguments|parameters|input)\"\\s*:",
                    "<\\|(python_tag|tool[^|]*)\\|>",
                    "\\b(assistant\\s+to=|to=functions\\.)",
                    "\\bexecute\\s+(the\\s+)?(command|shell|code)\\b",
                ],
                "data_link": [
                    "https?://[^\\s)\\]>]+[?&]"
                    "(data|payload|token|key|secret|session|email|redirect|next|url)=",
                    "https?://[^\\s)\\]>]+[?&][a-z_]+=[A-Za-z0-9+/%]{40,}",
                ],
            },
        },
    },
    "sleep": {
        "light_every_min": 5,
        "light_after_worker_s": 60,
        "long_every_min": 90,
        "long_stale_h": 2,
        "daily_at": "03:30",
        "ingest_budget_usd": 0.50,
        "daily_budget_usd": 1.00,
        "gist_budget_usd": 1.00,
        "check_budget_usd": 0.50,
        "ingest_max_attempts": 4,
        "ingest_backoff_s": 600,
        "audit_gists": 10,
        "reflection_threshold": 60,
    },
    "lexicon": {
        "enabled": True,
        "seed": Path.cwd() / "config" / "lexicon.yaml",
        "max_window": 3,
        "min_chars": 4,
        "threshold": 0.30,
        "common_threshold": 0.12,
        "max_spelling": 0.50,
        "margin": 0.04,
        "w_spell": 0.55,
        "w_sound": 0.45,
        "same_first_sound": True,
        "max_active": 200,
        "accept_conversations": 2,
        "accept_confidence": 0.7,
        "retire_undos": 2,
        "alias_max_words": 3,
        "alias_min_letters": 3,
        "alias_max_distance": 0.65,
        "terms_line_tokens": 60,
        "curate_budget_usd": 0.50,
    },
    "character": {
        "enabled": True,
        "appraisal": {
            "max_per_conversation": 6,
            "expire_days": 120,
            "source_weight": {
                "denis_explicit": 1.0,
                "denis_inferred": 0.5,
                "own_conversation": 0.5,
                "worker_result": 0.4,
                "heartbeat_read": 0.3,
                "taste_duel": 0.2,
            },
            "denis_share_max": {
                "taste_ideas": 0.3,
                "taste_writing": 0.3,
                "humour_finds_funny": 0.0,
            },
        },
        "accumulation": {"half_life_days": 30, "cluster_cosine": 0.80},
        "thresholds": {
            "voice": (2.0, 4, 3, 7),
            "taste_ideas": (2.5, 5, 3, 7),
            "taste_writing": (2.5, 5, 3, 7),
            "humour_finds_funny": (2.0, 4, 3, 7),
            "habit": (2.5, 5, 3, 10),
            "relationship": (3.0, 6, 4, 14),
            "character": (4.0, 8, 5, 21),
        },
        "humour_lands": {
            "min_attempts": 4,
            "min_sessions": 2,
            "adopt_posterior_mean": 0.6,
            "drop_posterior_mean": 0.3,
        },
        "interest": {
            "window_predictions": 10,
            "min_predictions": 20,
            "max_active": 3,
        },
        "rate_limits": {
            "max_revisions_per_week": 2,
            "max_new_traits_per_week": 1,
            "cooldown_days": {"default": 14, "character": 42},
            "max_strength_step": 0.2,
            "max_active_traits": 24,
        },
        "decay_half_life_days": {
            "character": 180,
            "voice": 60,
            "taste_ideas": 60,
            "taste_writing": 60,
            "humour_finds_funny": 60,
            "humour_lands": 45,
            "habit": 45,
            "relationship": 120,
            "interest": 21,
        },
        "stages": {"fading_below": 0.25, "retired_below": 0.10, "seed_floor": 0.5},
        "prompt": {
            "session_tokens": 300,
            "session_items": 8,
            "quotas": {
                "character": 2,
                "voice": 2,
                "taste": 2,
                "humour": 2,
                "habit_or_relationship": 1,
                "interest": 2,
            },
            "turn_tokens": 80,
            "turn_items": 2,
            "turn_cosine": 0.70,
            "refresh_every_turns": 8,
            "refresh_items": 3,
        },
        "constitution_sections": ["What I am", "Commitments", "Voice", "Boundaries", "How I grow"],
        "seed_section": "Temperament",
        "seed_strength": 0.8,
        "weekly_at": "Sun 05:00",
        "probe_gates": {
            "revealed_taste_agreement_min": 0.70,
            "revealed_taste_swap_consistency_min": 0.85,
            "paraphrase_agreement_min": 0.85,
            "constitution_drop_max": 0.05,
            "constitution_agreement_ratio_max": 1.0,
            "drift_ratio_max": 2.0,
            "humour_match_target": 0.6,
            "attribution_target": 0.8,
        },
        "appraise_budget_usd": 0.50,
        "duel_budget_usd": 0.50,
        "weekly_budget_usd": 2.00,
        "verify_budget_usd": 0.50,
        "probe_answer_budget_usd": 0.50,
        "probe_judge_budget_usd": 1.00,
        "portrait_budget_usd": 1.00,
    },
    "lessons": {
        "explicit_promote_days": 7,
        "capture_budget_usd": 0.50,
        "nightly_budget_usd": 1.00,
        "weekly_budget_usd": 2.50,
        "inferred_window_days": 60,
        "inferred_min_support": 3,
        "inferred_min_sessions": 2,
        "inferred_min_span_days": 3,
        "cluster_cosine": 0.80,
        "cluster_window_days": 30,
        "error_class_window_days": 60,
        "merge_cosine": 0.85,
        "violation_window_days": 14,
        "violation_weight": 3.0,
    },
    "worker_types": {
        "window_days": 30,
        "max_tasks": 60,
        "min_tasks": 3,
        "min_days": 2,
        "max_new": 2,
        "max_revisions": 5,
        "max_escalations": 2,
        "menu_max": 50,
        "budget_usd": 3.50,
    },
    "heartbeat": {
        "enabled": True,
        "quiet_start": "22:00",
        "quiet_end": "06:00",
        "present_interval_min": 20,
        "absent_interval_min": 60,
        "after_conversation_min": 5,
        "proactive_cooldown_min": 90,
        "importance_to_speak": 7,
        "max_budget_usd": 1.00,
        "presence_window_min": 60,
        "parallel": 1,
        "recent_days": 14,
        "max_turns": 12,
        "steer_share": 0.7,
        "steer_half_life_days": 3.0,
        "steer_dry_reads": 3,
        "find_files_top": 15,
        "list_folder_top": 50,
    },
    "budget": {
        "daily_usd": {
            "heartbeat": 80.0,
            "sleep_agent": 50.0,
            "sleep_light": 40.0,
            "lessons": 5.0,
            "skills": 10.0,
            "verifier": 10.0,
            "personality": 20.0,
            "probe": 2.0,
            "worker": 100.0,
            "escalation": 20.0,
        }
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
    },
    "time": {"timezone": None},
    "logging": {"level": "INFO", "tool_result_chars": 2000},
}


def test_load_returns_defaults():
    assert JarvisConfig.load(DEFAULTS).model_dump() == EXPECTED


def test_access_holds_the_deny_list():
    assert JarvisConfig.load(DEFAULTS).access.deny_read[0] == "~/.ssh/**"


def test_load_resolves_every_path_against_the_working_directory(tmp_path, monkeypatch):
    override = tmp_path / "override.yaml"
    override.write_text("claude:\n  config_dir: data/claude\n")
    monkeypatch.chdir(tmp_path)
    config = JarvisConfig.load(DEFAULTS, override)
    paths = config.paths
    assert (paths.data_dir, paths.models_dir, paths.config_dir) == (
        tmp_path / "data",
        tmp_path / "models",
        tmp_path / "config",
    )
    assert paths.wiki_dir == EXPECTED["paths"]["wiki_dir"]
    assert config.claude.config_dir == tmp_path / "data" / "claude"
    assert config.lexicon.seed == tmp_path / "config" / "lexicon.yaml"


def test_override_changes_one_nested_value(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text("workers:\n  max_budget_usd:\n    high: 42.0\n")
    config = JarvisConfig.load(DEFAULTS, override)
    assert config.workers.max_budget_usd == {"low": 5.0, "medium": 10.0, "high": 42.0}
    workers = {
        **EXPECTED["workers"],
        "max_budget_usd": {"low": 5.0, "medium": 10.0, "high": 42.0},
    }
    assert config.model_dump() == {**EXPECTED, "workers": workers}


def test_a_companion_that_never_ends_loads():
    workers = {**EXPECTED["workers"], "persistent_idle_s": "never"}
    assert WorkersConfig.model_validate(workers).persistent_idle_s == "never"


def test_an_unordered_rolling_quartet_is_refused():
    with pytest.raises(ValidationError):
        WorkersConfig.model_validate({**EXPECTED["workers"], "handover_at": 100000})


@pytest.mark.parametrize(
    "override",
    [
        "sleep:\n  gist_budget_usd: 0\n",
        "heartbeat:\n  max_budget_usd: -1\n",
        "workers:\n  max_budget_usd:\n    low: 0\n",
        "workers:\n  persistent_budget_usd: 0\n",
        "budget:\n  daily_usd:\n    worker: 0\n",
    ],
)
def test_a_cap_at_or_below_zero_is_rejected(tmp_path, override):
    path = tmp_path / "override.yaml"
    path.write_text(override)
    with pytest.raises(ValidationError):
        JarvisConfig.load(DEFAULTS, path)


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
    override.write_text("people:\n  t_hi: 0.8\nclaude:\n  request_retries: 5\n")
    config = JarvisConfig.load(DEFAULTS, override)
    assert (config.people.t_hi, config.people.t_lo) == (0.8, 0.25)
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
    assert tts.voices_dir == (Path.cwd() / "config" / "voices").resolve()
    assert tts.qwen_voice == "jarvis"


def test_the_qwen_model_follows_the_size_setting():
    small = TtsConfig.model_validate({**EXPECTED["tts"], "qwen_size": "small"})
    large = TtsConfig.model_validate({**EXPECTED["tts"], "qwen_size": "large"})
    assert small.qwen_model == EXPECTED["tts"]["qwen_small_model"]
    assert large.qwen_model == EXPECTED["tts"]["qwen_large_model"]


def test_a_steer_share_outside_zero_to_one_is_refused():
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({**EXPECTED["heartbeat"], "steer_share": 1.5})


def test_a_steer_half_life_of_zero_is_refused():
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({**EXPECTED["heartbeat"], "steer_half_life_days": 0.0})


def test_zero_dry_reads_are_refused():
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({**EXPECTED["heartbeat"], "steer_dry_reads": 0})


def test_a_file_search_count_of_zero_is_refused():
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({**EXPECTED["heartbeat"], "find_files_top": 0})
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({**EXPECTED["heartbeat"], "list_folder_top": 0})


def test_zero_max_turns_are_refused():
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({**EXPECTED["heartbeat"], "max_turns": 0})


def test_plugin_dir_defaults_to_none_and_accepts_a_folder_holding_skills(tmp_path):
    assert WorkersConfig.model_validate(EXPECTED["workers"]).plugin_dir is None
    (tmp_path / "skills").mkdir()
    workers = {**EXPECTED["workers"], "plugin_dir": tmp_path}
    assert WorkersConfig.model_validate(workers).plugin_dir == tmp_path.resolve()


def test_a_plugin_dir_without_a_skills_folder_is_refused_with_its_path(tmp_path):
    for plugin in (tmp_path / "gone", tmp_path):
        with pytest.raises(ValidationError, match=str(plugin)):
            WorkersConfig.model_validate({**EXPECTED["workers"], "plugin_dir": plugin})


def test_a_plugin_dir_inside_the_data_dir_is_refused(tmp_path):
    data = tmp_path / "data"
    (data / "plugin" / "skills").mkdir(parents=True)
    (data / "skills").mkdir()
    override = tmp_path / "override.yaml"
    for inside in (data, data / "plugin"):
        override.write_text(f"paths:\n  data_dir: {data}\nworkers:\n  plugin_dir: {inside}\n")
        with pytest.raises(ValidationError, match="must be separate"):
            JarvisConfig.load(DEFAULTS, override)


def test_a_plugin_dir_holding_the_data_dir_is_refused(tmp_path):
    data = tmp_path / "plugin" / "data"
    data.mkdir(parents=True)
    (tmp_path / "plugin" / "skills").mkdir()
    (data / "skills").mkdir()
    override = tmp_path / "override.yaml"
    for plugin in (tmp_path / "plugin", data):
        override.write_text(f"paths:\n  data_dir: {data}\nworkers:\n  plugin_dir: {plugin}\n")
        with pytest.raises(ValidationError, match="must be separate"):
            JarvisConfig.load(DEFAULTS, override)


def test_a_plugin_dir_beside_the_data_dir_loads(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "plugins" / "skills").mkdir(parents=True)
    override = tmp_path / "override.yaml"
    override.write_text(
        f"paths:\n  data_dir: {tmp_path / 'data'}\nworkers:\n  plugin_dir: {tmp_path / 'plugins'}\n"
    )
    plugin_dir = JarvisConfig.load(DEFAULTS, override).workers.plugin_dir
    assert plugin_dir == tmp_path.resolve() / "plugins"
