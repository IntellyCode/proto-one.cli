import numpy as np

from jarvis.audio.echo_canceller import EchoCanceller
from tests.audio.echo_recordings import recording, second_half_db

BLOCK = 480


def test_the_owner_s_recorded_echo_falls_30_db_in_the_second_half():
    mic = recording("3_echo_plain")
    ref = recording("3_echo_ref")
    canceller = EchoCanceller(False, True)
    whole = len(mic) // BLOCK * BLOCK
    cleaned = np.concatenate(
        [
            canceller.process(mic[i : i + BLOCK], ref[i : i + BLOCK])
            for i in range(0, whole, BLOCK)
        ]
    )

    assert second_half_db(mic) - second_half_db(cleaned) >= 30.0


def test_with_echo_cancellation_off_the_near_end_passes_through_the_high_pass_filter():
    t = np.arange(16_000) / 16_000
    near = (0.3 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    far = np.random.default_rng(2).uniform(-0.5, 0.5, 16_000).astype(np.float32)
    canceller = EchoCanceller(False, False)
    cleaned = np.concatenate(
        [canceller.process(near[i : i + BLOCK], far[i : i + BLOCK]) for i in range(0, 15840, BLOCK)]
    )
    half = len(cleaned) // 2
    kept = np.mean(cleaned[half:] ** 2) / np.mean(near[half : len(cleaned)] ** 2)
    assert 10 * np.log10(kept) > -1.0
