from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.config import JarvisConfig
from jarvis.config.reflection_config import ReflectionConfig

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")


def test_the_window_follows_the_responder_window():
    reflection, responder = DEFAULTS.reflection, DEFAULTS.responder
    assert (reflection.carry_verbatim, reflection.handover_at) == (
        responder.carry_verbatim,
        responder.handover_at,
    )
    assert (reflection.force_at, reflection.context_window) == (
        responder.force_at,
        responder.context_window,
    )


def test_out_of_order_window_numbers_fail_validation():
    data = DEFAULTS.reflection.model_dump() | {"handover_at": 900_000}
    with pytest.raises(ValidationError, match="carry_verbatim < handover_at < force_at"):
        ReflectionConfig.model_validate(data)
