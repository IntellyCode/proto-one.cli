from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.config import JarvisConfig
from jarvis.config.listen_config import ListenConfig

DEFAULTS = Path(__file__).parents[2] / "config" / "jarvis.yaml"


def test_the_section_holds_the_design_values():
    listen = JarvisConfig.load(DEFAULTS).listen
    assert (listen.name, listen.name_confidence) == ("Jarvis", 0.5)
    assert listen.sentence_gap_ms == 400
    assert (listen.wake_preroll_ms, listen.wake_window_s, listen.wake_back_s) == (300, 20.0, 10.0)
    assert (listen.preroll_s, listen.muted_pause_s) == (0.5, 1.0)


def test_every_field_is_required():
    with pytest.raises(ValidationError):
        ListenConfig(
            name="Ada",
            name_confidence=0.5,
            sentence_gap_ms=400,
            wake_preroll_ms=300,
            wake_window_s=20.0,
            wake_back_s=10.0,
            preroll_s=1.0,
        )
