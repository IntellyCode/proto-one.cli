from datetime import datetime

import pytest

from jarvis.heartbeat.quiet_hours import QuietHours

NIGHT = QuietHours("23:00", "08:00")


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, 6, hour, minute)


@pytest.mark.parametrize(
    ("hour", "minute", "quiet"),
    [
        (22, 59, False),
        (23, 0, True),
        (23, 59, True),
        (0, 0, True),
        (3, 30, True),
        (7, 59, True),
        (8, 0, False),
        (12, 0, False),
    ],
)
def test_night_window_spans_midnight(hour: int, minute: int, quiet: bool):
    assert NIGHT.contains(at(hour, minute)) is quiet


def test_daytime_window_and_empty_window():
    day = QuietHours("09:00", "17:00")
    assert not day.contains(at(8, 59))
    assert day.contains(at(9, 0))
    assert not day.contains(at(17, 0))
    assert not QuietHours("00:00", "00:00").contains(at(0, 0))


@pytest.mark.parametrize(
    ("hour", "minute", "seconds"),
    [(23, 0, 9 * 3600.0), (2, 0, 6 * 3600.0), (7, 59, 60.0), (12, 0, 20 * 3600.0)],
)
def test_seconds_to_end(hour: int, minute: int, seconds: float):
    assert NIGHT.seconds_to_end(at(hour, minute)) == seconds
