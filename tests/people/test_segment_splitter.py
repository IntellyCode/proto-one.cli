import numpy as np
import pytest

from jarvis.config.people_config import PeopleConfig
from jarvis.people.segment_splitter import SegmentSplitter
from tests.people.voices import ALEX, VARGA, ToneEmbedder, tone


@pytest.fixture
def splitter(config: PeopleConfig) -> SegmentSplitter:
    return SegmentSplitter(ToneEmbedder(), config)


def test_two_sentences_split_at_their_sentence_end(splitter: SegmentSplitter):
    runs = splitter.split(np.concatenate([tone(ALEX, 2.0), tone(VARGA, 2.0)]), 100.0, [102.0])
    assert [(r.start_s, r.end_s) for r in runs] == [(0.0, 2.0), (2.0, 4.0)]
    assert [int(np.argmax(r.vector)) for r in runs] == [ALEX, VARGA]


def test_a_short_sentence_in_one_breath_joins_the_next(splitter: SegmentSplitter):
    runs = splitter.split(tone(ALEX, 3.0), 100.0, [100.5])
    assert [(r.start_s, r.end_s) for r in runs] == [(0.0, 3.0)]
