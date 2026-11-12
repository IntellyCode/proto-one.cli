from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.config import JarvisConfig
from jarvis.config.reflection_config import ReflectionConfig

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")


def test_defaults_hold_the_plan_numbers():
    reflection = DEFAULTS.reflection
    assert reflection.effort == "medium"
    assert (reflection.bar_window, reflection.max_cases) == (30, 6)
    assert reflection.max_rules == 8


def test_roles_route_system_one_to_haiku_and_system_two_to_opus():
    assert DEFAULTS.claude.roles["responder"] == "haiku"
    assert DEFAULTS.claude.roles["reflect"] == "opus"
    assert DEFAULTS.responder.effort == "medium"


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


def test_effort_low_is_rejected():
    with pytest.raises(ValidationError):
        ReflectionConfig.model_validate(DEFAULTS.reflection.model_dump() | {"effort": "low"})


def test_out_of_order_window_numbers_fail_validation():
    data = DEFAULTS.reflection.model_dump() | {"handover_at": 900_000}
    with pytest.raises(ValidationError, match="carry_verbatim < handover_at < force_at"):
        ReflectionConfig.model_validate(data)
