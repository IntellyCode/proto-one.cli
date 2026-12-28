from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.config.listen_config import ListenConfig


def test_every_field_is_required():
    with pytest.raises(ValidationError):
        ListenConfig(
            name="Ada",
            wake_threshold=0.5,
            name_confidence=0.5,
            sentence_gap_ms=400,
            wake_preroll_ms=300,
            wake_window_s=20.0,
            wake_back_s=10.0,
            preroll_s=1.0,
        )


def test_the_wake_sound_takes_null():
    from tests.config.test_jarvis_config import EXPECTED

    assert ListenConfig(**{**EXPECTED["listen"], "wake_sound": None}).wake_sound is None


def test_a_missing_wake_sound_file_is_accepted():
    from tests.config.test_jarvis_config import EXPECTED

    listen = ListenConfig(**{**EXPECTED["listen"], "wake_sound": "/nowhere/tink.aiff"})
    assert listen.wake_sound == Path("/nowhere/tink.aiff")


def test_the_wake_sound_expands_the_home_folder():
    from tests.config.test_jarvis_config import EXPECTED

    listen = ListenConfig(**{**EXPECTED["listen"], "wake_sound": "~/sounds/tink.aiff"})
    assert listen.wake_sound == Path.home() / "sounds" / "tink.aiff"


def test_a_relative_wake_sound_is_refused():
    from tests.config.test_jarvis_config import EXPECTED

    with pytest.raises(ValidationError, match="listen.wake_sound needs an absolute path"):
        ListenConfig(**{**EXPECTED["listen"], "wake_sound": "sounds/tink.aiff"})


def test_a_missing_off_sound_file_is_refused():
    from tests.config.test_jarvis_config import EXPECTED

    with pytest.raises(ValidationError, match="listen.off_sound needs an existing file"):
        ListenConfig(**{**EXPECTED["listen"], "off_sound": "/nowhere/low.aiff"})


def test_the_off_sound_takes_derived():
    from tests.config.test_jarvis_config import EXPECTED

    assert ListenConfig(**{**EXPECTED["listen"], "off_sound": "derived"}).off_sound == "derived"
