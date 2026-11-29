import json
import sys
from pathlib import Path

import pytest

from jarvis.badge.transcription_badge import LEVEL_INTERVAL_S, TranscriptionBadge


class FakeStdin:
    """Records each line written and whether the pipe closed."""

    def __init__(self, broken: bool = False):
        self.lines: list[dict] = []
        self.closed = False
        self.broken = broken

    def write(self, text: str):
        """Records one JSON line, or fails like a gone helper."""
        if self.broken:
            raise BrokenPipeError("gone")
        self.lines.append(json.loads(text))

    def flush(self):
        """Flushes nothing."""

    def close(self):
        """Records the close."""
        self.closed = True


class FakeProcess:
    """A helper process with a recording stdin."""

    def __init__(self, broken: bool = False):
        self.stdin = FakeStdin(broken)
        self.waited = False

    def wait(self, timeout: float):
        """Records the wait."""
        self.waited = True

    def kill(self):
        """Kills nothing."""


def badge(broken: bool = False) -> tuple[TranscriptionBadge, FakeProcess, list, list[float]]:
    process = FakeProcess(broken)
    launched: list = []
    clock = [0.0]

    def popen(args, **kwargs):
        launched.append(args)
        return process

    made = TranscriptionBadge(Path("/tmp/badge.json"), popen=popen, now=lambda: clock[0])
    made.start()
    return made, process, launched, clock


def test_start_launches_the_helper_with_the_position_file():
    _, _, launched, _ = badge()
    assert launched == [[sys.executable, "-m", "jarvis.badge.badge_helper", "/tmp/badge.json"]]


def test_states_go_to_the_helper_as_json_lines():
    made, process, _, _ = badge()
    made.state("recording")
    made.state("hidden")
    assert process.stdin.lines == [{"state": "recording"}, {"state": "hidden"}]


def test_an_unknown_state_is_refused():
    made, _, _, _ = badge()
    with pytest.raises(ValueError):
        made.state("blinking")


def test_levels_map_decibels_to_zero_to_one_and_are_rate_limited():
    made, process, _, clock = badge()
    made.level(1.0)
    made.level(0.5)
    clock[0] += LEVEL_INTERVAL_S
    made.level(1e-6)
    assert process.stdin.lines == [{"level": 1.0}, {"level": 0.0}]


def test_a_gone_helper_stops_the_calls_quietly():
    made, process, _, _ = badge(broken=True)
    made.state("recording")
    made.state("hidden")
    assert process.stdin.lines == []


def test_close_closes_the_pipe_and_waits():
    made, process, _, _ = badge()
    made.close()
    made.close()
    assert process.stdin.closed and process.waited
