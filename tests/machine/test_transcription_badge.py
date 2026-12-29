from pathlib import Path

import pytest

from jarvis.helpers.helper_error import HelperError
from jarvis.machine.macos.transcription_badge import LEVEL_INTERVAL_S, TranscriptionBadge


class FakeHelper:
    """Stands in for `Helper`: records its spec, what is sent and whether it closed."""

    def __init__(self, fails: bool = False, **spec):
        self.spec = spec
        self.fails = fails
        self.sent: list[dict] = []
        self.started = False
        self.closed = 0

    def start(self):
        """Starts, or fails like a helper that cannot."""
        if self.fails:
            raise HelperError("badge helper exited with code 1")
        self.started = True

    def send(self, message: dict):
        """Records the message."""
        self.sent.append(message)

    def close(self):
        """Counts the close."""
        self.closed += 1


async def badge(fails: bool = False) -> tuple[TranscriptionBadge, list, list[float]]:
    helpers: list[FakeHelper] = []
    clock = [0.0]

    def factory(**spec):
        helpers.append(FakeHelper(fails, **spec))
        return helpers[-1]

    made = TranscriptionBadge(Path("/tmp/badge.json"), factory, lambda: clock[0])
    await made.start()
    return made, helpers, clock


async def test_start_launches_the_helper_with_the_position_file():
    made, [helper], _ = await badge()
    await made.close()

    assert helper.spec["module"] == "jarvis.machine.macos.badge_helper"
    assert helper.spec["spec"] == {"position_file": "/tmp/badge.json"}
    assert helper.started
    assert helper.closed == 1


async def test_states_go_to_the_helper():
    made, [helper], _ = await badge()
    made.state("recording")
    made.state("hidden")

    assert helper.sent == [{"state": "recording"}, {"state": "hidden"}]
    await made.close()


async def test_an_unknown_state_is_refused():
    made, _, _ = await badge()
    with pytest.raises(ValueError):
        made.state("blinking")
    await made.close()


async def test_levels_map_decibels_to_zero_to_one_and_are_rate_limited():
    made, [helper], clock = await badge()
    made.level(1.0)
    made.level(0.5)
    clock[0] += LEVEL_INTERVAL_S
    made.level(1e-6)

    assert helper.sent == [{"level": 1.0}, {"level": 0.0}]
    await made.close()


async def test_a_helper_that_cannot_start_leaves_the_calls_quiet():
    made, [helper], _ = await badge(fails=True)
    await made.close()
    made.state("recording")
    await made.close()

    assert helper.sent == []
    assert helper.closed == 1
