import asyncio
import contextlib
import io
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import preflight
from jarvis.app.jarvis_app import JarvisApp
from jarvis.app.preflight import RUN_DIRS, Preflight
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import TurnRecorded
from jarvis.lexicon.ordinary_words import VOCABULARY
from jarvis.memory import MemoryStore
from jarvis.sdk.text_delta import TextDelta
from jarvis.turns import proposal_gate
from tests.app.test_jarvis_app import RESULT, of_type, rig, runners, until
from tests.fakes.fake_embedder import FakeEmbedder
from tests.lessons.samples import capture
from tests.memory.samples import turn
from tests.sleep.samples import extraction, seed, verdicts
from tests.sleep.samples import reply as json_reply
from tests.workers.samples import answer_reply

__all__ = ["rig", "runners"]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)


@pytest.fixture(autouse=True)
def parakeet(config: JarvisConfig) -> Path:
    path = config.paths.models_dir / "parakeet-tdt-0.6b-v3"
    path.mkdir(parents=True)
    return path


def with_models(config: JarvisConfig) -> JarvisConfig:
    (config.paths.models_dir / "smart-turn-v3.2-cpu.onnx").write_bytes(b"w")
    return config


def escape(config: JarvisConfig, link: Path, target: Path) -> str:
    paths = config.paths
    return f"symlink {link} resolves to {target}, outside {paths.data_dir} and {paths.models_dir}"


def test_clean_environment_passes_both_modes(config: JarvisConfig):
    with_models(config)
    assert config.claude.config_dir is None
    assert Preflight().check(config, "voice") == []
    assert Preflight().check(config, "text") == []


def test_reports_an_api_key_in_the_environment(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert [error for error in Preflight().check(config, "text") if "ANTHROPIC_API_KEY" in error]


def test_reports_missing_smart_turn_in_voice_mode_and_parakeet_in_both(
    config: JarvisConfig, parakeet: Path
):
    smart_turn = config.paths.models_dir / "smart-turn-v3.2-cpu.onnx"
    assert Preflight().check(config, "voice") == [
        f"{smart_turn} is missing; run `jarvis fetch-models`"
    ]
    assert Preflight().check(config, "text") == []
    parakeet.rmdir()
    assert Preflight().check(config, "text") == [
        f"{parakeet} is missing; run `jarvis fetch-models`"
    ]
    assert len(Preflight().check(config, "voice")) == 2


def test_reports_a_missing_wiki(config: JarvisConfig, tmp_path: Path):
    paths = config.paths.model_copy(update={"wiki_dir": tmp_path / "absent"})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text")
    assert errors == [f"wiki directory {tmp_path / 'absent'} is missing"]


def absent_wiki(config: JarvisConfig, tmp_path: Path, **paths: Path) -> JarvisConfig:
    update = {"wiki_dir": tmp_path / "absent"} | paths
    return config.model_copy(update={"paths": config.paths.model_copy(update=update)})


def test_check_writes_accepts_write_locations_elsewhere_when_the_wiki_is_absent(
    config: JarvisConfig, tmp_path: Path
):
    """Replaces the assertion that `check_writes` returns the missing-wiki error alone."""
    assert Preflight().check_writes(absent_wiki(config, tmp_path)) == []


def test_check_writes_reports_a_models_dir_inside_the_configured_wiki_path(
    config: JarvisConfig, tmp_path: Path
):
    models = tmp_path / "absent" / "models"
    errors = Preflight().check_writes(absent_wiki(config, tmp_path, models_dir=models))
    assert errors == [
        f"models directory {models} lies inside the read-only wiki {tmp_path / 'absent'}"
    ]


def test_check_writes_reports_a_write_location_containing_the_configured_wiki_path(
    config: JarvisConfig, tmp_path: Path
):
    errors = Preflight().check_writes(absent_wiki(config, tmp_path, models_dir=tmp_path))
    assert errors == [
        f"models directory {tmp_path} contains the read-only wiki {tmp_path / 'absent'}"
    ]


def test_reports_a_data_dir_inside_the_wiki(config: JarvisConfig):
    data = config.paths.wiki_dir / "x"
    paths = config.paths.model_copy(update={"data_dir": data})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text")
    wiki = config.paths.wiki_dir
    assert f"data directory {data} lies inside the read-only wiki {wiki}" in errors
    assert f"log directory {data / 'logs'} lies inside the read-only wiki {wiki}" in errors


def test_reports_a_models_dir_containing_the_wiki(config: JarvisConfig):
    root = config.paths.wiki_dir.parent
    (root / "parakeet-tdt-0.6b-v3").mkdir()
    paths = config.paths.model_copy(update={"models_dir": root})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text")
    wiki = config.paths.wiki_dir
    assert errors == [f"models directory {root} contains the read-only wiki {wiki}"]


def test_reports_a_symlinked_log_dir_into_the_wiki(config: JarvisConfig):
    config.paths.data_dir.mkdir()
    (config.paths.data_dir / "logs").symlink_to(config.paths.wiki_dir)
    errors = Preflight().check(config, "text")
    logs = config.paths.data_dir / "logs"
    wiki = config.paths.wiki_dir
    assert errors == [
        f"log directory {logs} lies inside the read-only wiki {wiki}",
        f"log file {logs / 'jarvis.log'} lies inside the read-only wiki {wiki}",
        f"native log file {logs / 'native.log'} lies inside the read-only wiki {wiki}",
        escape(config, logs, wiki),
    ]


def test_reports_a_native_log_symlinked_to_a_wiki_file(config: JarvisConfig):
    page = config.paths.wiki_dir / "page.md"
    page.write_text("wiki text\n")
    logs = config.paths.data_dir / "logs"
    logs.mkdir(parents=True)
    native = logs / "native.log"
    native.symlink_to(page)
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [
        f"native log file {native} lies inside the read-only wiki {wiki}",
        escape(config, native, page),
    ]
    assert page.read_text() == "wiki text\n"


@pytest.mark.parametrize("name", RUN_DIRS)
def test_reports_a_symlinked_run_subdirectory_into_the_wiki(config: JarvisConfig, name: str):
    run = config.paths.data_dir / "run"
    run.mkdir(parents=True)
    (run / name).symlink_to(config.paths.wiki_dir)
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [
        f"{name} run directory {run / name} lies inside the read-only wiki {wiki}",
        escape(config, run / name, wiki),
    ]


def test_reports_a_symlinked_database_file_into_the_wiki(config: JarvisConfig):
    config.paths.data_dir.mkdir()
    database = config.paths.data_dir / "jarvis.db"
    database.symlink_to(config.paths.wiki_dir / "jarvis.db")
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [
        f"database file {database} lies inside the read-only wiki {wiki}",
        escape(config, database, wiki / "jarvis.db"),
    ]


def test_reports_a_symlinked_backups_dir_into_the_wiki(config: JarvisConfig):
    config.paths.data_dir.mkdir()
    backups = config.paths.data_dir / "backups"
    backups.symlink_to(config.paths.wiki_dir)
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [
        f"backups directory {backups} lies inside the read-only wiki {wiki}",
        escape(config, backups, wiki),
    ]


def test_reports_any_symlink_under_the_data_dir_leaving_it(config: JarvisConfig, tmp_path: Path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    deep = config.paths.data_dir / "run" / "responder" / "nested"
    deep.mkdir(parents=True)
    (deep / "J-1.md").symlink_to(elsewhere / "J-1.md")
    (deep / "inside").symlink_to(config.paths.data_dir / "run")
    errors = Preflight().check(config, "text")
    assert errors == [escape(config, deep / "J-1.md", elsewhere / "J-1.md")]


def test_accepts_relative_symlinks_inside_the_models_dir_and_reports_one_leaving_it(
    config: JarvisConfig, tmp_path: Path
):
    with_models(config)
    config.paths.data_dir.mkdir()
    snapshot = config.paths.models_dir / "models--x" / "snapshots" / "s-1"
    snapshot.mkdir(parents=True)
    blob = config.paths.models_dir / "models--x" / "blobs" / "b-1"
    blob.parent.mkdir()
    blob.write_bytes(b"w")
    (snapshot / "model.onnx").symlink_to(Path("..", "..", "blobs", "b-1"))
    (snapshot / "data").symlink_to(config.paths.data_dir)
    assert Preflight().check(config, "voice") == []
    (snapshot / "outside").symlink_to(tmp_path)
    assert Preflight().check(config, "voice") == [escape(config, snapshot / "outside", tmp_path)]


def test_reports_a_hard_linked_file_under_the_data_dir(config: JarvisConfig):
    page = config.paths.wiki_dir / "page.md"
    page.write_text("wiki text\n")
    logs = config.paths.data_dir / "logs"
    logs.mkdir(parents=True)
    (logs / "native.log").hardlink_to(page)
    errors = Preflight().check(config, "text")
    assert errors == [f"file {logs / 'native.log'} has a second hard link"]


def test_reports_a_hugging_face_cache_inside_the_wiki(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    hub = config.paths.wiki_dir / "huggingface" / "hub"
    monkeypatch.setattr(preflight.constants, "HF_HUB_CACHE", str(hub))
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [f"Hugging Face cache directory {hub} lies inside the read-only wiki {wiki}"]


def test_reports_a_data_dir_naming_the_wiki_in_another_case(config: JarvisConfig, tmp_path: Path):
    variant = tmp_path / "WIKI"
    if not variant.exists():
        pytest.skip("the filesystem of tmp_path is case-sensitive")
    data = variant / "x"
    paths = config.paths.model_copy(update={"data_dir": data})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text")
    wiki = config.paths.wiki_dir
    assert f"data directory {data} lies inside the read-only wiki {wiki}" in errors


def test_reports_a_symlinked_wiki_holding_the_data_dir(config: JarvisConfig, tmp_path: Path):
    link = tmp_path / "wiki-link"
    link.symlink_to(config.paths.data_dir.parent)
    paths = config.paths.model_copy(update={"wiki_dir": link})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text")
    assert f"data directory {config.paths.data_dir} lies inside the read-only wiki {link}" in errors


def test_reports_a_claude_login_dir_inside_the_wiki(config: JarvisConfig):
    login = config.paths.wiki_dir / ".claude"
    claude = config.claude.model_copy(update={"config_dir": login})
    errors = Preflight().check(config.model_copy(update={"claude": claude}), "text")
    wiki = config.paths.wiki_dir
    assert errors == [
        f"Claude login directory {login} lies inside the read-only wiki {wiki}",
        f"Claude settings file {login / '.claude.json'} lies inside the read-only wiki {wiki}",
    ]


def test_reports_an_inherited_claude_config_dir_inside_the_wiki(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    login = config.paths.wiki_dir / ".claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(login))
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [
        f"Claude login directory {login} lies inside the read-only wiki {wiki}",
        f"Claude settings file {login / '.claude.json'} lies inside the read-only wiki {wiki}",
    ]


def test_reports_a_default_claude_login_dir_inside_the_wiki(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("HOME", str(config.paths.wiki_dir))
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    pocket = wiki / ".cache" / "pocket_tts"
    login = wiki / ".claude"
    settings = wiki / ".claude.json"
    assert errors == [
        f"Pocket TTS cache directory {pocket} lies inside the read-only wiki {wiki}",
        f"Claude login directory {login} lies inside the read-only wiki {wiki}",
        f"Claude settings file {settings} lies inside the read-only wiki {wiki}",
    ]


def test_reports_a_default_claude_settings_file_symlinked_into_the_wiki(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    home = tmp_path / "home"
    home.mkdir()
    settings = home / ".claude.json"
    settings.symlink_to(config.paths.wiki_dir / ".claude.json")
    monkeypatch.setenv("HOME", str(home))
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [f"Claude settings file {settings} lies inside the read-only wiki {wiki}"]


def test_reports_a_hugging_face_xet_cache_containing_the_wiki(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    xet = config.paths.wiki_dir.parent
    monkeypatch.setattr(preflight.constants, "HF_XET_CACHE", str(xet))
    errors = Preflight().check(config, "text")
    wiki = config.paths.wiki_dir
    assert errors == [f"Hugging Face xet cache directory {xet} contains the read-only wiki {wiki}"]


def test_reports_an_unwritable_data_dir(config: JarvisConfig, tmp_path: Path):
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    paths = config.paths.model_copy(update={"data_dir": locked / "data"})
    errors = Preflight().check(config.model_copy(update={"paths": paths}), "text")
    locked.chmod(0o700)
    assert errors == [f"data directory {locked / 'data'} is unwritable"]


async def test_every_path_a_fake_run_creates_is_a_write_location(
    config: JarvisConfig,
    rig: SimpleNamespace,
    runners: list[SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(proposal_gate, "WORKER_IDLE_S", 0.05)
    (config.paths.models_dir / VOCABULARY).write_text(json.dumps({"joint": {"vocabulary": []}}))
    rig.gateway.denied = set()
    store = MemoryStore(config, EventBus(asyncio.get_running_loop()), FakeEmbedder())
    await store.open()
    await seed(store, [turn("T-1", "C-old", time.time() - 3600, "Short answers.", speaker="user")])
    await store.close()
    rig.gateway.script("responder", [TextDelta(text="Hello."), RESULT])
    rig.gateway.script("voice", [TextDelta(text="Hello."), RESULT])
    rig.gateway.script("sleep_agent", json_reply(extraction()))
    rig.gateway.script("verifier", json_reply(verdicts(1)))
    rig.gateway.script("lessons", json_reply(capture()))
    rig.gateway.script("worker", answer_reply())
    output = PlainTextOutput(io.StringIO())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=output):
        run = asyncio.create_task(JarvisApp(config, "text", heartbeat=False).run())
        await until(lambda: rig.gateway.opens)
        pipe.send_text("hello Jarvis\r")
        await until(lambda: len(of_type(rig.buses[0].events, TurnRecorded)) == 2)
        start_task = rig.brains[0].tools.tools[0]
        await start_task.handler({"question": "Who is Knight?", "effort": "low", "kind": "answer"})
        await until(lambda: len(of_type(rig.buses[0].events, TurnRecorded)) == 3)
        jobs = runners[0].jobs
        for job in [*jobs.long, *jobs.light, *jobs.daily, *jobs.weekly]:
            with contextlib.suppress(Exception):
                await job()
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
