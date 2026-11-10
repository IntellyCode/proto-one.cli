import time

import numpy as np
from tools.silent_sink import SilentSink

RATE = 24_000
BLOCK = 480


def make(calls: list) -> SilentSink:
    def callback(outdata, frames, time_info, status):
        outdata[:, 0] = 0.5
        calls.append((time.monotonic(), outdata.shape, frames))

    return SilentSink(
        samplerate=RATE,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=callback,
    )


def test_blocks_are_requested_at_playback_speed():
    calls: list = []
    sink = make(calls)
    sink.start()
    time.sleep(0.5)
    sink.stop()
    sink.close()
    stamps = [stamp for stamp, _, _ in calls]
    period = BLOCK / RATE
    assert all(shape == (BLOCK, 1) and frames == BLOCK for _, shape, frames in calls)
    assert abs((stamps[-1] - stamps[0]) - period * (len(stamps) - 1)) < 0.02
    assert 22 <= len(calls) <= 27
    assert sink.frames_played == BLOCK * len(calls)


def test_no_blocks_arrive_after_close():
    calls: list = []
    sink = make(calls)
    sink.start()
    time.sleep(0.1)
    sink.close()
    count = len(calls)
    time.sleep(0.1)
    assert len(calls) == count
    assert isinstance(sink.frames_played, int)
    assert np.isfinite(sink.frames_played)


def test_close_before_start_does_nothing():
    make([]).close()
