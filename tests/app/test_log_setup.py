import os
import stat
import time
from pathlib import Path

import pytest
from loguru import logger

from jarvis.app.log_setup import LogSetup


@pytest.fixture(autouse=True)
def no_sinks():
    yield
    logger.remove()


def config_for(base_config, data_dir: Path, debug: bool):
    return base_config.model_copy(
        update={
            "paths": base_config.paths.model_copy(update={"data_dir": data_dir}),
            "logging": base_config.logging.model_copy(update={"debug": debug}),
        }
    )


def test_the_health_log_holds_info_and_the_debug_record_holds_debug(base_config, tmp_path):
    LogSetup(config_for(base_config, tmp_path, debug=True)).install()
    logger.debug("a decision threshold=0.5")
    logger.info("an event")
    logger.remove()
    health = (tmp_path / "logs" / "jarvis.log").read_text()
    record = (tmp_path / "logs" / "debug.log").read_text()
    assert "Jarvis starting: run=R-" in health
    assert "an event" in health
    assert "a decision" not in health
    assert "a decision threshold=0.5" in record
    assert "an event" in record


def test_debug_log_is_absent_when_debug_is_off(base_config, tmp_path):
    LogSetup(config_for(base_config, tmp_path, debug=False)).install()
    logger.debug("a decision")
    logger.remove()
    assert (tmp_path / "logs" / "jarvis.log").exists()
    assert not (tmp_path / "logs" / "debug.log").exists()


def test_log_files_are_private_and_the_folder_is_private(base_config, tmp_path):
    LogSetup(config_for(base_config, tmp_path, debug=True)).install()
    logger.remove()
    assert stat.S_IMODE((tmp_path / "logs" / "jarvis.log").stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "logs" / "debug.log").stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "logs").stat().st_mode) == 0o700


def test_a_raw_log_over_file_mb_is_renamed_with_a_date_stamp(base_config, tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    native = logs / "native.log"
    native.write_bytes(b"x" * (base_config.logging.file_mb * 1024**2 + 1))
    os.utime(native, (time.time(), time.time()))
    LogSetup(config_for(base_config, tmp_path, debug=False)).install()
    logger.remove()
    assert not native.exists()
    stamped = [path.name for path in logs.glob("native.*.log")]
    assert len(stamped) == 1
