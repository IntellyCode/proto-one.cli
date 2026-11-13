import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from loguru import logger

from jarvis import cli
from jarvis.cli import main


@pytest.fixture(autouse=True)
def clean_logs():
    yield
    logger.remove()


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    rig = SimpleNamespace(apps=[], fetched=[], errors=[])

    class FakeApp:
        def __init__(self, config, mode, heartbeat, **options):
            app = SimpleNamespace(config=config, mode=mode, heartbeat=heartbeat, options=options)
            rig.apps.append(app)

        async def run(self) -> int:
            return 0

    class FakePreflight:
        def check(self, config, mode) -> list[str]:
            return rig.errors

        def check_writes(self, config) -> list[str]:
            return rig.errors

    class FakeFetcher:
        def __init__(self, config):
            pass

        def fetch(self, names: list[str]):
            rig.fetched.append(names)

    monkeypatch.setattr(cli, "JarvisApp", FakeApp)
    monkeypatch.setattr(cli, "Preflight", FakePreflight)
    monkeypatch.setattr(cli, "ModelFetcher", FakeFetcher)
    return rig


def test_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as exit_:
        main(["--help"])
    assert exit_.value.code == 0
    out = capsys.readouterr().out
    assert "fetch-models" in out and "calibrate" in out
    assert "A local voice assistant for your Mac." in out
    assert "camera" not in out


def test_the_parser_rejects_no_camera(rig, tmp_path: Path):
    with pytest.raises(SystemExit) as exit_:
        main(["--no-camera", "--data-dir", str(tmp_path)])
    assert exit_.value.code == 2
    assert rig.apps == []


def test_plain_run_starts_voice_mode_with_heartbeat_and_no_vision_flag(rig, tmp_path: Path):
    assert main(["--data-dir", str(tmp_path)]) == 0
    app = rig.apps[0]
    assert (app.mode, app.heartbeat, app.options) == ("voice", True, {})
    assert app.config.paths.data_dir == tmp_path
    assert app.config.turns.eot.mode == "normal"
    assert (tmp_path / "logs" / "jarvis.log").exists()


def test_every_flag_reaches_the_app(rig, tmp_path: Path):
    override = tmp_path / "override.yaml"
    override.write_text("ui:\n  show_partials: false\n")
    argv = ["--text", "--no-heartbeat", "--patient", "--config", str(override)]
    assert main([*argv, "--data-dir", str(tmp_path)]) == 0
    app = rig.apps[0]
    assert (app.mode, app.heartbeat, app.options) == ("text", False, {})
    assert app.config.turns.eot.mode == "patient"
    assert app.config.ui.show_partials is False
    assert app.config.ui.status_line is True


def test_preflight_errors_stop_the_run(rig, tmp_path: Path, capsys):
    rig.errors = ["wiki directory /absent is missing"]
    assert main(["--text", "--data-dir", str(tmp_path)]) == 1
    assert rig.apps == []
    assert capsys.readouterr().err == "jarvis: wiki directory /absent is missing\n"


def test_fetch_models_fetches_all_or_the_named_models(rig, tmp_path: Path):
    assert main(["--data-dir", str(tmp_path), "fetch-models"]) == 0
    assert main(["--data-dir", str(tmp_path), "fetch-models", "parakeet", "embedder"]) == 0
    assert rig.fetched == [cli.MODEL_NAMES, ["parakeet", "embedder"]]
    assert len(cli.MODEL_NAMES) == 5
    assert rig.apps == []


def test_calibrate_prints_the_report_of_an_empty_pause_log(rig, tmp_path: Path, capsys):
    assert main(["--data-dir", str(tmp_path), "calibrate"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Calibration: {")
    assert '"n_pauses": 0' in out and '"calibration": null' in out
    assert "Replay" not in out
    assert not (tmp_path / "turn_calibration.json").exists()
    assert rig.apps == []


def log_config(base_config, data_dir: Path, level: str = "INFO"):
    return base_config.model_copy(
        update={
            "paths": base_config.paths.model_copy(update={"data_dir": data_dir}),
            "logging": base_config.logging.model_copy(update={"level": level}),
        }
    )


def test_the_log_records_info_and_leaves_out_debug(base_config, tmp_path: Path):
    cli._log_to(log_config(base_config, tmp_path))
    logger.info("an event")
    logger.debug("a word heard")
    logger.remove()
    text = (tmp_path / "logs" / "jarvis.log").read_text()
    assert "an event" in text
    assert "a word heard" not in text


def test_debug_level_records_debug_lines(base_config, tmp_path: Path):
    cli._log_to(log_config(base_config, tmp_path, "DEBUG"))
    logger.debug("a word heard")
    logger.remove()
    assert "a word heard" in (tmp_path / "logs" / "jarvis.log").read_text()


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
