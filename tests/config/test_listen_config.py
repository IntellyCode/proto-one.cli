from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from jarvis.config.listen_config import ListenConfig

DEFAULTS = Path(__file__).parents[2] / "config" / "jarvis.yaml"
SHIPPED = yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))["listen"]


def listen(**changes) -> ListenConfig:
    return ListenConfig(**{**SHIPPED, **changes})


def test_every_field_is_required():
    with pytest.raises(ValidationError):
        ListenConfig(name="Ada", idle_s=300)


def test_the_wake_sound_takes_null():
    assert listen(wake_sound=None).wake_sound is None


def test_a_missing_wake_sound_file_is_accepted():
    assert listen(wake_sound="/nowhere/tink.aiff").wake_sound == Path("/nowhere/tink.aiff")


def test_the_wake_sound_expands_the_home_folder():
    sound = listen(wake_sound="~/sounds/tink.aiff").wake_sound
    assert sound == Path.home() / "sounds" / "tink.aiff"


def test_a_relative_wake_sound_is_refused():
    with pytest.raises(ValidationError, match="listen.wake_sound needs an absolute path"):
        listen(wake_sound="sounds/tink.aiff")


def test_a_missing_off_sound_file_is_refused():
    with pytest.raises(ValidationError, match="listen.off_sound needs an existing file"):
        listen(off_sound="/nowhere/low.aiff")


def test_the_off_sound_takes_derived():
    assert listen(off_sound="derived").off_sound == "derived"
