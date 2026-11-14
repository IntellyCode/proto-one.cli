import pytest
from pydantic import ValidationError

from jarvis.config.logging_config import LoggingConfig


def test_the_level_accepts_info_and_debug_and_refuses_trace():
    assert LoggingConfig(level="INFO", tool_result_chars=2000).level == "INFO"
    assert LoggingConfig(level="DEBUG", tool_result_chars=2000).level == "DEBUG"
    with pytest.raises(ValidationError):
        LoggingConfig(level="TRACE", tool_result_chars=2000)
