import pytest

from jarvis.audio.levels import SILENCE_DBFS
from jarvis.audio.noise_floor import NoiseFloor


def test_the_floor_is_the_low_percentile_of_the_window_and_forgets_older_blocks():
    floor = NoiseFloor(window_s=1.0, percentile=20)
    assert floor.level == SILENCE_DBFS
    for k in range(31):
        floor.add(-60.0 if k % 5 else -20.0)
    assert floor.level == pytest.approx(-60.0)
    for _ in range(31):
        floor.add(-30.0)
    assert floor.level == pytest.approx(-30.0)
