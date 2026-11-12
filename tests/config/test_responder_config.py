from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.config import JarvisConfig
from jarvis.config.responder_config import ResponderConfig

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").responder


def test_defaults_hold_the_rolling_window_numbers():
    assert (DEFAULTS.carry_verbatim, DEFAULTS.handover_at, DEFAULTS.force_at) == (
        128_000,
        500_000,
        800_000,
    )
    assert DEFAULTS.context_window == 1_000_000


def test_defaults_hold_medium_effort_and_the_connection_lines():
    assert DEFAULTS.effort == "medium"
    assert len(DEFAULTS.connection_line) == 2
    assert all("{owner}" in line for line in DEFAULTS.connection_line)


def test_effort_low_is_rejected():
    with pytest.raises(ValidationError):
        ResponderConfig.model_validate(DEFAULTS.model_dump() | {"effort": "low"})


@pytest.mark.parametrize(
    ("carry_verbatim", "handover_at", "force_at", "context_window"),
    [
        (500_000, 500_000, 800_000, 1_000_000),
        (128_000, 900_000, 800_000, 1_000_000),
        (128_000, 500_000, 800_000, 800_000),
        (128_000, 500_000, 1_200_000, 1_000_000),
    ],
)
def test_out_of_order_window_numbers_fail_validation(
    carry_verbatim: int, handover_at: int, force_at: int, context_window: int
):
    data = DEFAULTS.model_dump() | {
        "carry_verbatim": carry_verbatim,
        "handover_at": handover_at,
        "force_at": force_at,
        "context_window": context_window,
    }
    with pytest.raises(ValidationError, match="carry_verbatim < handover_at < force_at"):
        ResponderConfig.model_validate(data)
