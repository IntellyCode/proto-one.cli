import pytest
from pydantic import ValidationError

from jarvis.config.listen_config import ListenConfig


def test_every_field_is_required():
    with pytest.raises(ValidationError):
        ListenConfig(
            name="Ada",
            wake="general",
            wake_model="comma",
            wake_threshold=0.5,
            name_confidence=0.5,
            sentence_gap_ms=400,
            wake_preroll_ms=300,
            wake_window_s=20.0,
            wake_back_s=10.0,
            preroll_s=1.0,
        )


def test_a_missing_wake_sound_file_is_refused():
    from tests.config.test_jarvis_config import EXPECTED

    with pytest.raises(ValidationError, match="existing file"):
        ListenConfig(**{**EXPECTED["listen"], "wake_sound": "/nowhere/tink.aiff"})


def test_a_missing_off_sound_file_is_refused():
    from tests.config.test_jarvis_config import EXPECTED

    with pytest.raises(ValidationError, match="listen.off_sound needs an existing file"):
        ListenConfig(**{**EXPECTED["listen"], "off_sound": "/nowhere/low.aiff"})


def test_the_off_sound_takes_derived():
    from tests.config.test_jarvis_config import EXPECTED

    assert ListenConfig(**{**EXPECTED["listen"], "off_sound": "derived"}).off_sound == "derived"
