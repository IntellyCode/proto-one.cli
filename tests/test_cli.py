import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from loguru import logger

from jarvis import app as application
from jarvis import cli
from jarvis.cli import main


@pytest.fixture(autouse=True)
def clean_logs():
    yield
    logger.remove()


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    rig = SimpleNamespace(apps=[], fetched=[], errors=[], warnings=[])

    class FakeApp:
        def __init__(self, config, mode, machine, **options):
            app = SimpleNamespace(config=config, mode=mode, options=options)
            rig.apps.append(app)

        async def run(self) -> int:
            return 0

    class FakePreflight:
        def check(self, config, mode, machine) -> list[str]:
            return rig.errors

        def check_writes(self, config) -> list[str]:
            return rig.errors

        def warnings(self, config) -> list[str]:
            return rig.warnings

    class FakeFetcher:
        def __init__(self, config, machine):
            pass

        def required(self) -> list[str]:
            return ["parakeet", "embedder", "pocket-tts"]

        def listing(self, names: list[str]) -> list[str]:
            return [f"{name}: present" for name in names]

        def fetch(self, names: list[str]):
            rig.fetched.append(names)

    monkeypatch.setattr(application, "JarvisApp", FakeApp)
    monkeypatch.setattr(cli, "Preflight", FakePreflight)
    monkeypatch.setattr(cli, "ModelFetcher", FakeFetcher)
    monkeypatch.setattr(cli, "LOCAL", tmp_path / "absent.yaml")
    return rig


def test_the_parser_rejects_no_camera(rig, tmp_path: Path):
    with pytest.raises(SystemExit) as exit_:
        main(["--no-camera", "--data-dir", str(tmp_path)])
    assert exit_.value.code == 2
    assert rig.apps == []


def test_plain_run_starts_voice_mode(rig, tmp_path: Path):
    assert main(["--data-dir", str(tmp_path)]) == 0
    app = rig.apps[0]
    assert (app.mode, app.options) == ("voice", {})
    assert app.config.paths.data_dir == tmp_path
    assert (tmp_path / "logs" / "jarvis.log").exists()


def test_a_warning_is_printed_and_jarvis_starts(rig, capsys, tmp_path: Path):
    rig.warnings = ["the word list is missing"]
    assert main(["--data-dir", str(tmp_path)]) == 0
    assert "jarvis: the word list is missing" in capsys.readouterr().err
    assert len(rig.apps) == 1


def test_every_flag_reaches_the_app(rig, tmp_path: Path):
    override = tmp_path / "override.yaml"
    override.write_text("ui:\n  show_partials: false\n")
    argv = ["--text", "--config", str(override)]
    assert main([*argv, "--data-dir", str(tmp_path)]) == 0
    app = rig.apps[0]
    assert (app.mode, app.options) == ("text", {})
    assert app.config.ui.show_partials is False
    assert app.config.ui.status_line is True


def test_a_present_local_file_is_merged(rig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    local = tmp_path / "local.yaml"
    local.write_text("ui:\n  show_partials: false\n")
    monkeypatch.setattr(cli, "LOCAL", local)
    assert main(["--data-dir", str(tmp_path)]) == 0
    app = rig.apps[0]
    assert app.config.ui.show_partials is False
    assert app.config.ui.status_line is True


def test_the_config_flag_takes_the_place_of_the_local_file(
    rig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    local = tmp_path / "local.yaml"
    local.write_text("ui:\n  show_partials: false\n")
    monkeypatch.setattr(cli, "LOCAL", local)
    override = tmp_path / "override.yaml"
    override.write_text("ui:\n  status_line: false\n")
    assert main(["--config", str(override), "--data-dir", str(tmp_path)]) == 0
    app = rig.apps[0]
    assert app.config.ui.status_line is False
    assert app.config.ui.show_partials is True


def test_a_misspelt_setting_stops_the_start_with_one_line(rig, tmp_path: Path, capsys):
    override = tmp_path / "override.yaml"
    override.write_text("ui:\n  show_partial: false\n")
    assert main(["--config", str(override), "--data-dir", str(tmp_path)]) == 1
    assert capsys.readouterr().err == (
        f"jarvis: {override}: unknown setting ui.show_partial; did you mean ui.show_partials? "
        "Correct or delete the line.\n"
    )
    assert rig.apps == []


def test_a_removed_setting_is_said_once_logged_and_jarvis_starts(rig, tmp_path: Path, capsys):
    override = tmp_path / "override.yaml"
    override.write_text("turns:\n  tick_ms: 50\n")
    assert main(["--config", str(override), "--data-dir", str(tmp_path)]) == 0
    logger.complete()
    line = f"{override}: turns.tick_ms is ignored: "
    assert capsys.readouterr().err.count(line) == 1
    assert line in (tmp_path / "logs" / "jarvis.log").read_text(encoding="utf-8")
    assert len(rig.apps) == 1


def test_preflight_errors_stop_the_run(rig, tmp_path: Path, capsys):
    rig.errors = ["wiki directory /absent is missing"]
    assert main(["--text", "--data-dir", str(tmp_path)]) == 1
    assert rig.apps == []
    assert capsys.readouterr().err == "jarvis: wiki directory /absent is missing\n"


def test_fetch_models_fetches_all_or_the_named_models(rig, tmp_path: Path):
    assert main(["--data-dir", str(tmp_path), "fetch-models"]) == 0
    assert main(["--data-dir", str(tmp_path), "fetch-models", "parakeet", "embedder"]) == 0
    assert rig.fetched == [["parakeet", "embedder", "pocket-tts"], ["parakeet", "embedder"]]
    assert "qwen" in cli.MODEL_NAMES
    assert rig.apps == []


def test_fetch_models_list_prints_each_model_and_downloads_nothing(rig, tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path), "fetch-models", "--list"]) == 0
    assert capsys.readouterr().out == (
        "parakeet: present\nembedder: present\npocket-tts: present\n"
    )
    assert rig.fetched == []
    assert not (tmp_path / "logs").exists()


def test_a_start_with_pending_init_steps_names_init_and_starts(rig, tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path)]) == 0
    assert "init steps pending (folders); run `uv run jarvis init`" in capsys.readouterr().out
    assert len(rig.apps) == 1


def log_config(base_config, data_dir: Path):
    return base_config.model_copy(
        update={"paths": base_config.paths.model_copy(update={"data_dir": data_dir})}
    )


def test_a_traceback_in_the_log_holds_no_local_values(base_config, tmp_path: Path):
    cli._log_to(log_config(base_config, tmp_path))
    try:
        secret = "words heard"
        len(secret) / 0
    except ZeroDivisionError:
        logger.exception("a pass failed")
    logger.remove()
    text = (tmp_path / "logs" / "jarvis.log").read_text()
    assert "ZeroDivisionError" in text
    assert "words heard" not in text


def test_a_new_log_file_is_private(base_config, tmp_path: Path):
    cli._log_to(log_config(base_config, tmp_path))
    logger.info("an event")
    logger.remove()
    assert stat.S_IMODE((tmp_path / "logs" / "jarvis.log").stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "logs").stat().st_mode) == 0o700


def test_init_reports_an_unwritable_file_in_one_line_and_exits_1(tmp_path, capsys):
    path = tmp_path / "CLAUDE.md"
    path.write_text("# mine\n")
    path.chmod(0o400)

    assert main(["init", "--claude-md", str(path), "--claude-md-section"]) == 1

    err = capsys.readouterr().err
    assert str(path) in err
    assert err.count("\n") == 1


def test_init_reports_a_failing_step_in_one_line_and_exits_1(monkeypatch, tmp_path, capsys):
    class FailingInitializer:
        def __init__(self, config, claude_md, plugin, permissions):
            self.step = "the folders"

        def claude_md(self, consent) -> str:
            return "ok"

        async def run(self) -> list[str]:
            raise RuntimeError("Claude is logged out")

    monkeypatch.setattr(cli, "Initializer", FailingInitializer)

    assert main(["init", "--claude-md", str(tmp_path / "CLAUDE.md")]) == 1

    captured = capsys.readouterr()
    line = "jarvis: init failed at the folders: Claude is logged out\n"
    assert captured.err == line


def test_init_takes_its_own_data_dir(monkeypatch, tmp_path):
    seen = []

    class RecordingInitializer:
        def __init__(self, config, claude_md, plugin, permissions):
            seen.append(config.paths.data_dir)
            self.step = "the folders"

        def claude_md(self, consent) -> str:
            return "ok"

        async def run(self) -> list[str]:
            return []

    monkeypatch.setattr(cli, "Initializer", RecordingInitializer)
    scratch = tmp_path / "scratch"

    md = str(tmp_path / "C.md")

    assert main(["init", "--data-dir", str(scratch), "--claude-md", md]) == 0
    assert main(["--data-dir", str(tmp_path / "top"), "init", "--claude-md", md]) == 0
    assert seen == [scratch.resolve(), (tmp_path / "top").resolve()]


def init_with(monkeypatch, tmp_path, argv, tty, answer=None):
    seen = []

    class Recording:
        def __init__(self, config, claude_md, plugin, permissions):
            self.step = "the folders"

        def claude_md(self, consent) -> str:
            seen.append(None if consent is None else consent("Q?"))
            return "ok"

        async def run(self) -> list[str]:
            return []

    monkeypatch.setattr(cli, "Initializer", Recording)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: tty)
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    assert main(["init", "--claude-md", str(tmp_path / "C.md"), *argv]) == 0
    return seen


def test_init_asks_on_a_terminal_and_adds_the_section_on_a_yes(monkeypatch, tmp_path):
    assert init_with(monkeypatch, tmp_path, [], True, "y") == [True]
    assert init_with(monkeypatch, tmp_path, [], True, "") == [False]
    assert init_with(monkeypatch, tmp_path, [], True, "no") == [False]


def test_init_without_a_terminal_cannot_ask_and_the_flag_adds_without_asking(monkeypatch, tmp_path):
    assert init_with(monkeypatch, tmp_path, [], False) == [None]
    assert init_with(monkeypatch, tmp_path, ["--claude-md-section"], False) == [True]
    assert init_with(monkeypatch, tmp_path, ["--claude-md-section"], True, "n") == [True]
