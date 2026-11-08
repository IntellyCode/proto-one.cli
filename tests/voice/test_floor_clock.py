from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.voice.floor_clock import FloorClock

VOICE = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").voice


def clock(playing=lambda: False, start: float = 100.0, **update) -> FloorClock:
    return FloorClock(VOICE.model_copy(update=update), playing, start)


def test_a_held_line_plays_at_aside_gap_s_after_the_last_sound():
    subject = clock(aside_gap_s=2.0, min_gap_s=0.5)
    assert not subject.releases(101.999)
    assert subject.releases(102.0)


def test_a_sound_while_jarvis_plays_restarts_the_silence():
    playing = {"on": True}
    subject = clock(lambda: playing["on"], aside_gap_s=2.0, min_gap_s=0.5)
    subject.watch(103.0)
    playing["on"] = False
    assert not subject.releases(104.999)
    assert subject.releases(105.0)


def test_a_released_line_counts_as_the_latest_sound():
    subject = clock(aside_gap_s=0.5, min_gap_s=0.5)
    subject.spoke(200.0)
    assert not subject.releases(200.499)
    assert subject.releases(200.5)


def test_a_line_keeps_min_gap_s_from_the_previous_line():
    subject = clock(aside_gap_s=0.5, min_gap_s=5.0)
    subject.spoke(200.0)
    assert not subject.releases(204.999)
    assert subject.releases(205.0)


def test_a_request_for_more_time_is_due_from_wait_after_s():
    subject = clock(wait_after_s=5.0)
    assert not subject.wait_due(104.999)
    assert subject.wait_due(105.0)
    assert subject.wait_due(500.0)
