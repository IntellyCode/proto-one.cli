from pathlib import Path

import pytest
from tools.echo_check.echo_analysis import EchoAnalysis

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
