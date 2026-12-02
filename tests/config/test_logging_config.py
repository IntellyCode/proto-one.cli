import pytest
from pydantic import ValidationError

from jarvis.config.logging_config import LoggingConfig

VALUES = {"debug": False, "keep_days": 14, "max_total_mb": 2048, "file_mb": 50, "heartbeat_min": 15}


def test_the_shipped_values_validate():
    assert LoggingConfig(**VALUES).file_mb == 50


def test_the_budget_holds_four_files_and_no_more():
    assert LoggingConfig(**(VALUES | {"file_mb": 512, "max_total_mb": 2048})).file_mb == 512
    with pytest.raises(ValidationError):
        LoggingConfig(**(VALUES | {"file_mb": 513, "max_total_mb": 2048}))


def test_keep_days_is_at_least_one():
    with pytest.raises(ValidationError):
        LoggingConfig(**(VALUES | {"keep_days": 0}))
