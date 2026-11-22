import numpy as np

from jarvis.audio.echo_canceller import EchoCanceller
from tests.audio.echo_recordings import recording, second_half_db

BLOCK = 480


def test_the_owner_s_recorded_echo_falls_30_db_in_the_second_half():
    mic = recording("3_echo_plain")
    ref = recording("3_echo_ref")
    canceller = EchoCanceller()
    whole = len(mic) // BLOCK * BLOCK
    cleaned = np.concatenate(
        [
            canceller.process(mic[i : i + BLOCK], ref[i : i + BLOCK])
            for i in range(0, whole, BLOCK)
        ]
    )

    assert second_half_db(mic) - second_half_db(cleaned) >= 30.0
