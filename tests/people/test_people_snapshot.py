import numpy as np
import pytest

from jarvis.contracts import Person
from jarvis.people.roster import Roster
from jarvis.people.track_assigner import TrackAssigner
from tests.people.voices import DENIS, VARGA, voice

VARGA_ROW = Person(
    person_id="PN-L", name="Varga", guest_number=None, created_ts=1.0, last_spoken_ts=None
)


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


def test_the_snapshot_vector_is_a_unit_vector():
    tracks = TrackAssigner()
    tracks.place(voice(DENIS), 2.0)
    assert np.linalg.norm(tracks.snapshot()[0].vector) == pytest.approx(1.0)


def test_a_restored_roster_lists_its_people_in_order():
    roster = Roster()
    roster.restore([VARGA_ROW], {}, {}, None)
    assert roster.present == [VARGA_ROW]
    assert roster.person("PN-L") == VARGA_ROW
