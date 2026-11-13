import pytest
from pydantic import ValidationError

from jarvis.config.findings_config import FindingsConfig


def test_min_cosine_inside_zero_and_one_is_accepted():
    assert FindingsConfig(min_cosine=0.5).min_cosine == 0.5


def test_min_cosine_at_zero_or_one_is_refused():
    with pytest.raises(ValidationError):
        FindingsConfig(min_cosine=0.0)
    with pytest.raises(ValidationError):
        FindingsConfig(min_cosine=1.0)
