import pytest
from pydantic import ValidationError

from jarvis.config.show_config import ShowConfig
from tests.config.test_jarvis_config import EXPECTED


def test_the_shipped_block_loads():
    config = ShowConfig.model_validate(EXPECTED["show"])
    assert (config.width, config.height, config.ack_s) == (760, 560, 5.0)


def test_an_ack_of_zero_is_refused():
    with pytest.raises(ValidationError):
        ShowConfig.model_validate({**EXPECTED["show"], "ack_s": 0})


def test_a_width_of_zero_is_refused():
    with pytest.raises(ValidationError):
        ShowConfig.model_validate({**EXPECTED["show"], "width": 0})


def test_an_artifact_file_count_of_zero_is_refused():
    with pytest.raises(ValidationError):
        ShowConfig.model_validate({**EXPECTED["show"], "artifact_files": 0})
