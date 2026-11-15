import pytest

from jarvis.people.track_assigner import TrackAssigner
from tests.people.voices import DENIS, VARGA, voice


def test_restored_tracks_keep_their_means_seconds_and_current_track():
    tracks = TrackAssigner()
    tracks.place(voice(DENIS), 2.0)
    tracks.place(voice(DENIS), 1.0)
    tracks.place(voice(VARGA), 2.0)
    restored = TrackAssigner()
    restored.restore(tracks.snapshot(), tracks.current)
    assert restored.current == tracks.current == 1
    assert [restored.seconds(i) for i in range(2)] == [3.0, 2.0]
    for mean, expected in zip(restored.means, tracks.means, strict=True):
        assert mean == pytest.approx(expected)


def test_a_restored_track_takes_the_next_segment_of_its_voice():
    tracks = TrackAssigner()
    tracks.place(voice(DENIS), 2.0)
    tracks.place(voice(VARGA), 2.0)
    restored = TrackAssigner()
    restored.restore(tracks.snapshot(), tracks.current)
    assert restored.place(voice(DENIS), 2.0) == 0
    assert restored.place(voice(VARGA), 2.0) == 1
