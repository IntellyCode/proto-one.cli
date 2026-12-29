import asyncio
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import preflight as preflight_module
from jarvis.app.jarvis_app import JarvisApp
from jarvis.app.preflight import Preflight
from jarvis.config import JarvisConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import TurnRecorded
from jarvis.lexicon.ordinary_words import VOCABULARY
from jarvis.machine.machine import Machine
from tests.app.test_jarvis_app import RESULT, AppEmbedder, of_type, rig, until
from tests.fakes.speak_call import speak
from tests.rig.computer import computer

__all__ = ["rig"]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)


@pytest.fixture(autouse=True)
def logged_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight_module.ClaudeLogin, "is_logged_in", lambda self, config_dir: True)


@pytest.fixture(autouse=True)
def parakeet(config: JarvisConfig) -> Path:
    path = config.paths.models_dir / "parakeet-tdt-0.6b-v3"
    path.mkdir(parents=True)
    return path


def escape(config: JarvisConfig, link: Path, target: Path) -> str:
    paths = config.paths
    return f"symlink {link} resolves to {target}, outside {paths.data_dir} and {paths.models_dir}"


def test_clean_environment_passes_both_modes(config: JarvisConfig):
    assert config.claude.config_dir is None
    assert Preflight().check(config, "voice", computer(config)) == []
    assert Preflight().check(config, "text", computer(config)) == []


def test_reports_an_api_key_in_the_environment(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert [
        error
        for error in Preflight().check(config, "text", computer(config))
        if "ANTHROPIC_API_KEY" in error
    ]


def test_reports_missing_parakeet_in_voice_mode_only(config: JarvisConfig, parakeet: Path):
    assert Preflight().check(config, "text", computer(config)) == []
    parakeet.rmdir()
    missing = [f"{parakeet} is missing; run `uv run jarvis fetch-models`"]
    assert Preflight().check(config, "text", computer(config)) == []
    assert Preflight().check(config, "voice", computer(config)) == missing


def test_warns_about_a_wake_sound_file_that_is_missing(config: JarvisConfig, tmp_path: Path):
    assert Preflight().warnings(config) == []
    tink = tmp_path / "tink.aiff"
    listen = config.listen.model_copy(update={"wake_sound": tink})
    warnings = Preflight().warnings(config.model_copy(update={"listen": listen}))
    assert warnings == [f"listen.wake_sound {tink} is missing; Jarvis starts without the on cue"]
    tink.write_bytes(b"")
    assert Preflight().warnings(config.model_copy(update={"listen": listen})) == []


def test_reports_a_missing_folder(config: JarvisConfig, tmp_path: Path):
    paths = config.paths.model_copy(update={"wiki_dir": tmp_path / "absent"})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text", computer(config))
    assert errors == [
        f"the folder Jarvis reads, {tmp_path / 'absent'}, is missing; set paths.wiki_dir in "
        "config/local.yaml to a folder on this Mac"
    ]


def test_reports_a_missing_preset(config: JarvisConfig, tmp_path: Path):
    empty = tmp_path / "empty-config"
    empty.mkdir()
    paths = config.paths.model_copy(update={"config_dir": empty})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text", computer(config))
    preset = empty / "presets" / "jarvis.md"
    assert errors == [
        f"the character preset {preset} is missing; set personality.preset in "
        "config/local.yaml to a preset in config/presets"
    ]


def test_reports_a_logged_out_claude(config: JarvisConfig, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        preflight_module.ClaudeLogin, "is_logged_in", lambda self, config_dir: False
    )
    assert Preflight().check(config, "text", computer(config)) == [
        "Claude is logged out; run `claude` in a terminal and log in"
    ]


def test_reports_the_qwen_model_when_the_engine_is_qwen(config: JarvisConfig, tmp_path: Path):
    tts = config.tts.model_copy(
        update={"engine": "qwen", "qwen_size": "small", "qwen_small_model": tmp_path / "qwen"}
    )
    config = config.model_copy(update={"tts": tts})
    missing = (
        f"the Qwen speech model {tts.qwen_model} is missing and tts.engine is qwen; "
        "run `uv run jarvis fetch-models qwen`"
    )
    assert missing in Preflight().check(config, "voice", computer(config))
    assert missing not in Preflight().check(config, "text", computer(config))


def test_reports_a_symlinked_log_dir_into_the_wiki(config: JarvisConfig):
    config.paths.data_dir.mkdir()
    (config.paths.data_dir / "logs").symlink_to(config.paths.wiki_dir)
    errors = Preflight().check(config, "text", computer(config))
    logs = config.paths.data_dir / "logs"
    wiki = config.paths.wiki_dir
    assert errors == [escape(config, logs, wiki)]


def test_reports_any_symlink_under_the_data_dir_leaving_it(config: JarvisConfig, tmp_path: Path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    deep = config.paths.data_dir / "run" / "responder" / "nested"
    deep.mkdir(parents=True)
    (deep / "J-1.md").symlink_to(elsewhere / "J-1.md")
    (deep / "inside").symlink_to(config.paths.data_dir / "run")
    errors = Preflight().check(config, "text", computer(config))
    assert errors == [escape(config, deep / "J-1.md", elsewhere / "J-1.md")]


def test_reports_a_hard_linked_file_under_the_data_dir(config: JarvisConfig):
    page = config.paths.wiki_dir / "page.md"
    page.write_text("wiki text\n")
    logs = config.paths.data_dir / "logs"
    logs.mkdir(parents=True)
    (logs / "native.log").hardlink_to(page)
    errors = Preflight().check(config, "text", computer(config))
    assert errors == [f"file {logs / 'native.log'} has a second hard link"]


def test_reports_an_unwritable_data_dir(config: JarvisConfig, tmp_path: Path):
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    paths = config.paths.model_copy(update={"data_dir": locked / "data"})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text", computer(config))
    locked.chmod(0o700)
    assert errors == [f"data directory {locked / 'data'} is unwritable"]


def qwen_tts(config: JarvisConfig, voices: Path, name: str) -> TtsConfig:
    return config.tts.model_copy(
        update={"engine": "qwen", "voices_dir": voices, "qwen_voice": name}
    )


def test_a_missing_qwen_clip_names_the_voice_the_folder_and_the_names(
    config: JarvisConfig, tmp_path: Path
):
    voices = tmp_path / "voices"
    voices.mkdir()
    (voices / "alex.wav").write_bytes(b"w")
    (voices / "alex.txt").write_text("Hello there.\n")
    errors = Preflight().check_voice(qwen_tts(config, voices, "maya"))
    assert len(errors) == 1
    assert "'maya'" in errors[0]
    assert "maya.wav" in errors[0]
    assert str(voices) in errors[0]
    assert "alex" in errors[0]


def test_an_unknown_pocket_voice_names_the_voices_it_knows(config: JarvisConfig):
    tts = config.tts.model_copy(update={"engine": "pocket", "voice": "maya"})
    errors = Preflight().check_voice(tts)
    assert len(errors) == 1
    assert "'maya'" in errors[0]
    assert "stuart_bell" in errors[0]


async def test_every_path_a_fake_run_creates_is_a_write_location(
    config: JarvisConfig, rig: SimpleNamespace
):
    (config.paths.models_dir / VOCABULARY).write_text(json.dumps({"joint": {"vocabulary": []}}))
    rig.gateway.script("responder", [*speak("Hello."), RESULT])
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", Machine(embedder=AppEmbedder())).run())
        await until(lambda: rig.gateway.opens)
        pipe.send_text("hello Jarvis\r")
        await until(lambda: len(of_type(rig.buses[0].events, TurnRecorded)) == 2)
        pipe.send_text("\x04")
        assert await asyncio.wait_for(run, 10.0) == 0
    data_dir = config.paths.data_dir
    locations = set(Preflight().write_locations(config).values())
    holders = locations - {data_dir, data_dir / "run"}
    created = set(data_dir.rglob("*"))
    assert {data_dir / "logs" / "native.log", data_dir / "run" / "prompts"} <= created
    assert {path for path in created if path not in locations and path.parent not in holders} == (
        set()
    )
