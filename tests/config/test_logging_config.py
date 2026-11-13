import pytest
from pydantic import ValidationError

from jarvis.config.logging_config import LoggingConfig


def test_the_level_accepts_info_and_debug_and_refuses_trace():
    assert LoggingConfig(level="INFO").level == "INFO"
    assert LoggingConfig(level="DEBUG").level == "DEBUG"
    with pytest.raises(ValidationError):
        LoggingConfig(level="TRACE")
