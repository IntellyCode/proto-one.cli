import pytest
from pydantic import ValidationError

from jarvis.config.automation_config import AutomationConfig
from tests.config.test_jarvis_config import EXPECTED


def test_a_poll_of_zero_is_refused():
    with pytest.raises(ValidationError):
        AutomationConfig.model_validate({**EXPECTED["automation"], "poll_s": 0})


def test_a_screen_presence_of_zero_is_refused():
    with pytest.raises(ValidationError):
        AutomationConfig.model_validate({**EXPECTED["automation"], "screen_presence_s": 0})
