import numpy as np
import pytest

from jarvis.config.people_config import PeopleConfig
from jarvis.people.segment_splitter import SegmentSplitter
from tests.people.voices import DENIS, VARGA, ToneEmbedder, tone


@pytest.fixture
def splitter(config: PeopleConfig) -> SegmentSplitter:
    return SegmentSplitter(ToneEmbedder(), config)


def test_a_segment_of_one_voice_is_one_run(splitter: SegmentSplitter):
    runs = splitter.split(tone(DENIS, 5.0))
    assert [(r.start_s, r.end_s) for r in runs] == [(0.0, 5.0)]


def test_a_segment_under_the_minimum_is_one_run(splitter: SegmentSplitter):
    runs = splitter.split(np.concatenate([tone(DENIS, 1.4), tone(VARGA, 1.4)]))
    assert len(runs) == 1


def test_two_voices_split_at_their_change_of_voice(splitter: SegmentSplitter):
    runs = splitter.split(np.concatenate([tone(DENIS, 4.0), tone(VARGA, 3.0)]))
    assert len(runs) == 2
    assert runs[0].start_s == 0.0
    assert runs[0].end_s == runs[1].start_s == pytest.approx(4.0, abs=0.5)
    assert runs[1].end_s == pytest.approx(7.0)
    assert [int(np.argmax(r.vector)) for r in runs] == [DENIS, VARGA]


def test_three_runs_alternate_voices(splitter: SegmentSplitter):
    audio = np.concatenate([tone(DENIS, 3.0), tone(VARGA, 3.0), tone(DENIS, 3.0)])
    runs = splitter.split(audio)
    assert [int(np.argmax(r.vector)) for r in runs] == [DENIS, VARGA, DENIS]
    assert runs[-1].end_s == pytest.approx(9.0)


def test_a_silent_segment_is_one_run(splitter: SegmentSplitter):
    assert len(splitter.split(np.zeros(5 * 16000, dtype=np.float32))) == 1
