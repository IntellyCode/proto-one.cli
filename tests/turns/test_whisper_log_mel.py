from pathlib import Path

import numpy as np

from jarvis.turns.whisper_log_mel import WhisperLogMel

RATE = 16_000


def voice(seconds: float, seed: int = 0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    noise = np.random.default_rng(seed).standard_normal(t.size)
    return (0.3 * np.sin(2 * np.pi * 220 * t) * np.sin(np.pi * t) + 0.02 * noise).astype(
        np.float32
    )


def test_eight_seconds_yield_80_by_800_float32():
    features = WhisperLogMel()(voice(8.0))
    assert features.shape == (80, 800)
    assert features.dtype == np.float32


def test_short_audio_is_zero_padded_at_the_front():
    audio = voice(3.0)
    padded = np.concatenate([np.zeros(5 * RATE, np.float32), audio])
    extractor = WhisperLogMel()
    np.testing.assert_array_equal(extractor(audio), extractor(padded))


def test_long_audio_keeps_the_last_eight_seconds():
    audio = voice(11.0)
    extractor = WhisperLogMel()
    np.testing.assert_array_equal(extractor(audio), extractor(audio[-8 * RATE :]))


def test_silence_maps_to_the_floor():
    np.testing.assert_allclose(WhisperLogMel()(np.zeros(RATE, np.float32)), -1.5)


REFERENCE = Path(__file__).parent / "whisper_reference.npy"


def test_matches_the_whisper_feature_extractor_at_the_voice_onset_and_the_end():
    audio = np.concatenate([np.zeros(3 * RATE, np.float32), voice(5.0)])
    features = WhisperLogMel()(audio)
    window = np.concatenate([features[:, 290:330], features[:, 780:800]], axis=1)
    assert np.abs(window - np.load(REFERENCE)).max() < 1e-3
