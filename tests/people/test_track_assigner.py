import pytest

from jarvis.contracts import TrackState
from jarvis.people.track_assigner import MIN_EVIDENCE_S, TrackAssigner
from tests.people.voices import DENIS, VARGA, STRANGER, voice

LONG_S = 2.0
SHORT_S = 0.8
T_LO = 0.55


def test_close_segments_share_a_track_and_a_new_voice_opens_one(tracks: TrackAssigner):
    assert tracks.place(voice(DENIS), 1.5) == 0
    assert tracks.place(voice(DENIS, 0.8), 2.0) == 0
    assert tracks.place(voice(VARGA), LONG_S) == 1
    assert len(tracks.embeddings(0)) == 2
    assert tracks.seconds(0) == 3.5
    assert tracks.means[1] @ voice(VARGA) == pytest.approx(1.0)
    assert tracks.current == 1


def test_a_short_segment_inherits_the_current_track(tracks: TrackAssigner):
    tracks.place(voice(DENIS), LONG_S)
    assert SHORT_S < MIN_EVIDENCE_S
    assert tracks.place(voice(DENIS, 0.3), SHORT_S) == 0
    assert len(tracks.means) == 1


def test_a_short_run_far_from_every_track_stays_off_the_tracks(tracks: TrackAssigner):
    assert tracks.place(voice(DENIS), 2.0) == 0
    assert tracks.place(voice(STRANGER), SHORT_S) is None
    assert len(tracks.means) == 1
    assert tracks.current == 0
    assert len(tracks.embeddings(0)) == 1


def test_a_short_segment_moves_to_a_track_it_matches_by_the_change_margin(
    tracks: TrackAssigner,
):
    tracks.place(voice(DENIS), LONG_S)
    tracks.place(voice(VARGA), LONG_S)
    assert tracks.place(voice(DENIS, 0.9), SHORT_S) == 0
    assert tracks.current == 0


def test_a_split_voice_merges_once_its_pooled_means_agree(tracks: TrackAssigner):
    tracks.place(voice(DENIS), LONG_S)
    assert tracks.place(voice(DENIS, 0.2, towards=STRANGER), LONG_S) == 1
    assert tracks.merge() is None
    assert tracks.place(voice(DENIS, 0.7, towards=STRANGER), LONG_S) == 1
    assert tracks.merge() == (0, 1)
    assert len(tracks.means) == 1
    assert tracks.current == 0
    assert tracks.seconds(0) == 3 * LONG_S


def test_join_adds_to_the_given_track(tracks: TrackAssigner):
    tracks.place(voice(DENIS), LONG_S)
    assert tracks.join(0, voice(DENIS, 0.9), SHORT_S) == 0
    assert len(tracks.embeddings(0)) == 2
    assert tracks.current == 0


def test_join_without_a_track_opens_one_for_a_long_run(tracks: TrackAssigner):
    assert tracks.join(None, voice(VARGA), LONG_S) == 0
    assert len(tracks.means) == 1
    assert tracks.current == 0


def _two_tracks(tracks: TrackAssigner) -> None:
    tracks.restore(
        [
            TrackState(vector=voice(DENIS).tolist(), seconds=LONG_S),
            TrackState(vector=voice(DENIS, 0.6, towards=STRANGER).tolist(), seconds=LONG_S),
        ],
        0,
    )


def test_tracks_the_gallery_scores_alike_merge(tracks: TrackAssigner):
    _two_tracks(tracks)
    assert tracks.merge(lambda mean: {"owner": 0.9 if mean[STRANGER] < 0.5 else 0.85}) == (0, 1)
    assert len(tracks.means) == 1


def test_a_persons_own_threshold_decides_the_assignment(tracks: TrackAssigner):
    assert tracks.assign([{"P-C": 0.40}], 0.19, {"P-C": 0.48}) == [None]
    assert tracks.assign([{"P-C": 0.40}], 0.19, {"P-C": 0.30}) == ["P-C"]


def test_two_tracks_are_assigned_to_two_different_people(tracks: TrackAssigner):
    scores = [{"owner": 0.9, "P-L": 0.65}, {"owner": 0.8, "P-L": 0.75}]
    assert tracks.assign(scores, T_LO) == ["owner", "P-L"]


def test_one_person_claims_one_track_and_the_other_stays_unknown(tracks: TrackAssigner):
    scores = [{"owner": 0.9}, {"owner": 0.85}]
    assert tracks.assign(scores, T_LO) == ["owner", None]
