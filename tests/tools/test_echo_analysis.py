from pathlib import Path

import numpy as np
import pytest
from tools.echo_check import EchoCheck
from tools.echo_check.echo_analysis import EchoAnalysis
from tools.echo_check.echo_session import WAVS
from tools.echo_check.empty_recording_error import EmptyRecordingError

from jarvis.config import JarvisConfig
from tests.tools.synthetic_session import write_synthetic_session


@pytest.mark.models
def test_a_synthetic_session_analyses_into_both_tables(
    base_config: JarvisConfig, migrated_database: Path, tmp_path: Path
):
    write_synthetic_session(tmp_path, base_config, migrated_database)
    report = EchoAnalysis(base_config).run(tmp_path)
    print(report)
    for row in ("Plain microphone", "AEC3 pywebrtc", "AEC3 livekit", "macOS voice processing"):
        assert row in report
    assert "Run 4, AEC3 livekit" in report
    assert "Run 6, macOS voice processing" in report


@pytest.mark.models
def test_a_missing_run_is_reported_and_the_others_are_analysed(
    base_config: JarvisConfig, migrated_database: Path, tmp_path: Path
):
    write_synthetic_session(tmp_path, base_config, migrated_database)
    (tmp_path / WAVS["talk_processed"]).unlink()
    report = EchoAnalysis(base_config).run(tmp_path)
    assert "Missing runs: 6" in report
    assert "| Run 6, macOS voice processing | missing |" in report
    assert "| macOS voice processing | " in report
    assert "Run 4, AEC3 livekit" in report


def test_an_empty_run_raises_one_line_naming_the_run(base_config: JarvisConfig, tmp_path: Path):
    check = EchoCheck(base_config)
    with pytest.raises(EmptyRecordingError, match="Run 5 captured no audio.*microphone permission"):
        check._keep(tmp_path, 5, {"echo_processed": np.zeros(0, np.float32)})
    assert not (tmp_path / WAVS["echo_processed"]).exists()
