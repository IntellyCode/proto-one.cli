from pathlib import Path

import numpy as np
import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.token_classifier import TokenClassifier
from tests.turns.fakes import FakeProsodyMeter, tokens

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
AUDIO = np.zeros(16_000, np.float32)


def extractor(meter: FakeProsodyMeter | None = None) -> FeatureExtractor:
    return FeatureExtractor(
        TokenClassifier(DEFAULTS.turns.eot.hold_words), meter or FakeProsodyMeter()
    )


def test_question_features():
    heard = tokens("What is the plan for today?", 10.0)
    features = extractor().at_onset(heard, AUDIO, 8.8, 10.0)
    assert features.last_token_class == "question"
    assert features.wh_or_aux_question
    assert (features.n_words, features.short_utterance) == (6, False)
    assert features.utterance_s == pytest.approx(1.2)


def test_short_utterance_and_its_period():
    features = extractor().at_onset(tokens("Hi there.", 10.0), AUDIO, 9.5, 10.0)
    assert (features.last_token_class, features.n_words) == ("period", 2)
    assert features.short_utterance
    assert not features.wh_or_aux_question


def test_late_punctuation_stamps_leave_word_timing_unchanged():
    plain = extractor().at_onset(tokens("That is my first question.", 10.0), AUDIO, 9.0, 10.0)
    late = extractor().at_onset(
        tokens("That is my first question.", 10.0, punctuation_lag_s=1.5), AUDIO, 9.0, 10.0
    )
    assert late == plain
    assert plain.final_word_ratio == pytest.approx(1.0)


def test_final_lengthening_and_rate():
    heard = tokens("so I would like to know the answers and", 10.0)
    heard[-1] = heard[-1].model_copy(update={"start_ts": 9.4})
    features = extractor().at_onset(heard, AUDIO, 6.0, 10.0)
    durations = [0.2] * 8 + [0.6]
    assert features.final_word_ratio == pytest.approx(0.6 / np.mean(durations))
    assert features.rate_ratio == pytest.approx((9 / 2.0) / (9 / 4.0))
    assert features.last_token_class == "conjunction"


def test_prosody_comes_from_the_meter():
    meter = FakeProsodyMeter(slope=-12.5, drop=-8.0)
    features = extractor(meter).at_onset(tokens("fine", 10.0), AUDIO, 9.7, 10.0)
    assert (features.pitch_slope_st_s, features.rms_drop_db) == (-12.5, -8.0)
    assert meter.lengths == [len(AUDIO)]


def test_no_tokens():
    features = extractor().at_onset([], AUDIO, 9.0, 10.0)
    assert (features.last_token_class, features.n_words) == ("other", 0)
    assert features.short_utterance
    assert (features.final_word_ratio, features.rate_ratio) == (None, None)
    assert features.values()["final_word_ratio"] == 1.0
