import pytest
from pydantic import ValidationError

from jarvis.config.ui_config import GLOBAL_KEYS, UiConfig

BASE = {
    "show_partials": False,
    "status_line": True,
    "mode": "plate",
    "fps": 10,
    "color_system": "auto",
}


def test_the_global_keys_default_to_interrupt_and_mute_and_leave_transcription_off():
    assert UiConfig(**BASE).global_keys == GLOBAL_KEYS
    assert "transcribe" not in GLOBAL_KEYS


def test_a_transcription_key_is_accepted_when_bound():
    keys = {**GLOBAL_KEYS, "transcribe": "ctrl+cmd+z"}
    assert UiConfig(**BASE, global_keys=keys).global_keys == keys


def test_a_map_with_some_of_the_keys_registers_those():
    keys = {"mute": "ctrl+cmd+m"}
    assert UiConfig(**BASE, global_keys=keys).global_keys == keys


def test_an_unknown_key_name_is_refused():
    with pytest.raises(ValidationError, match="interrupt, mute and transcribe"):
        UiConfig(**BASE, global_keys={"dictate": "ctrl+cmd+d"})
