import threading
import time

import numpy as np
from tools.file_mic import FileMic

RATE = 16_000
BLOCK = 80


def until(condition, timeout: float = 2.0) -> None:
    """Waits for `condition` to hold, checking every millisecond, and asserts before `timeout`."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.001)


def make(waveform: np.ndarray, blocks: list, finished: threading.Event) -> FileMic:
    return FileMic(
        waveform,
        finished,
        samplerate=RATE,
        blocksize=BLOCK,
        device=None,
        channels=1,
        dtype="float32",
        callback=lambda indata, frames, time_info, status: blocks.append(
            (time.monotonic(), indata.copy(), frames)
        ),
    )


def test_blocks_carry_the_waveform_then_silence_at_real_time():
    waveform = np.arange(BLOCK * 3 + 100, dtype=np.float32)
    blocks: list = []
    finished = threading.Event()
    mic = make(waveform, blocks, finished)
    mic.start()
    assert finished.wait(2.0)
    until(lambda: len(blocks) > 4)
    mic.stop()
    mic.close()
    stamps = [stamp for stamp, _, _ in blocks]
    data = np.concatenate([block[:, 0] for _, block, _ in blocks])
    assert all(block.shape == (BLOCK, 1) and frames == BLOCK for _, block, frames in blocks)
    assert np.array_equal(data[: len(waveform)], waveform)
    assert not data[len(waveform) : BLOCK * 4].any()
    assert len(blocks) > 4
    assert (stamps[3] - stamps[0]) >= 3 * BLOCK / RATE - 0.005
    assert (stamps[3] - stamps[0]) < 3 * BLOCK / RATE + 0.05


def test_finished_is_set_when_the_last_waveform_block_is_delivered():
    waveform = np.ones(BLOCK * 2, np.float32)
    blocks: list = []
    finished = threading.Event()
    mic = make(waveform, blocks, finished)
    assert not finished.is_set()
    mic.start()
    assert finished.wait(2.0)
    mic.close()
    assert len(blocks) >= 2


def test_close_before_start_does_nothing():
    mic = make(np.zeros(BLOCK, np.float32), [], threading.Event())
    mic.close()
