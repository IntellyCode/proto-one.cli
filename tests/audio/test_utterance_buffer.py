import numpy as np
import pytest

from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.audio.utterance_buffer import UtteranceBuffer

BLOCK_S = BLOCK_SIZE / SAMPLE_RATE


def block(value: float) -> np.ndarray:
    return np.full(BLOCK_SIZE, value, dtype=np.float32)


def test_begin_keeps_300_ms_of_pre_roll():
    buffer = UtteranceBuffer(300, 20.0)
    for i in range(20):
        buffer.push(block(i), 100.0 + i * BLOCK_S)
    buffer.begin("U-1")
    audio = buffer.audio()
    assert buffer.utterance_id == "U-1"
    assert len(audio) == 4800
    assert audio[-1] == 19.0
    assert buffer.start_ts == pytest.approx(100.0 + 20 * BLOCK_S - 0.3)


def test_short_history_starts_at_the_first_block():
    buffer = UtteranceBuffer(300, 20.0)
    buffer.push(block(1.0), 100.0)
    buffer.push(block(2.0), 100.0 + BLOCK_S)
    buffer.begin("U-1")
    assert len(buffer.audio()) == 2 * BLOCK_SIZE
    assert buffer.start_ts == pytest.approx(100.0)


def test_open_utterance_grows_and_returns_its_tail():
    buffer = UtteranceBuffer(300, 20.0)
    buffer.push(block(0.0), 0.0)
    buffer.begin("U-1")
    for i in range(1, 400):
        buffer.push(block(0.5), i * BLOCK_S)
    assert len(buffer.audio()) == 400 * BLOCK_SIZE
    tail = buffer.audio(8.0)
    assert len(tail) == 8 * SAMPLE_RATE
    assert tail.dtype == np.float32


def test_clear_closes_the_utterance_and_keeps_the_ring():
    buffer = UtteranceBuffer(300, 20.0)
    buffer.push(block(1.0), 0.0)
    buffer.begin("U-1")
    buffer.clear()
    assert buffer.utterance_id is None
    assert len(buffer.audio()) == 0
    buffer.push(block(2.0), BLOCK_S)
    buffer.begin("U-2")
    assert len(buffer.audio()) == 2 * BLOCK_SIZE


def test_slice_starts_at_the_requested_sample():
    buffer = UtteranceBuffer(300, 20.0)
    for i in range(10):
        buffer.push(block(float(i)), 100.0 + i * BLOCK_S)
    audio = buffer.slice(100.0 + 3.5 * BLOCK_S)
    assert len(audio) == 10 * BLOCK_SIZE - round(3.5 * BLOCK_SIZE)
    assert audio[0] == 3.0
    assert audio[-1] == 9.0


def test_between_cuts_the_open_utterance_by_time():
    buffer = UtteranceBuffer(300, 20.0)
    buffer.push(block(0.0), 100.0)
    buffer.begin("U-1")
    for i in range(1, 6):
        buffer.push(block(float(i)), 100.0 + i * BLOCK_S)
    audio = buffer.between(100.0 + 2 * BLOCK_S, 100.0 + 4 * BLOCK_S)
    assert len(audio) == 2 * BLOCK_SIZE
    assert (audio[0], audio[-1]) == (2.0, 3.0)


def test_first_ts_is_the_oldest_retained_block():
    buffer = UtteranceBuffer(300, 1.5 * BLOCK_S)
    for i in range(3):
        buffer.push(block(float(i)), 100.0 + i * BLOCK_S)
    assert buffer.first_ts == pytest.approx(100.0 + BLOCK_S)


def test_first_ts_is_none_when_empty():
    assert UtteranceBuffer(300, 20.0).first_ts is None


def test_the_ring_keeps_its_last_seconds():
    buffer = UtteranceBuffer(300, 1.0)
    for i in range(40):
        buffer.push(block(float(i)), 100.0 + i * BLOCK_S)
    audio = buffer.slice(0.0)
    assert len(audio) == 32 * BLOCK_SIZE
    assert audio[0] == 8.0


def test_audio_grows_without_copying_the_whole_utterance():
    buffer = UtteranceBuffer(300, 20.0)
    pushed = [block(float(i)) for i in range(1000)]
    buffer.push(pushed[0], 0.0)
    buffer.begin("U-1")
    for i, piece in enumerate(pushed[1:], 1):
        buffer.push(piece, i * BLOCK_S)
    audio = buffer.audio()
    assert np.array_equal(audio, np.concatenate(pushed))
    assert np.shares_memory(buffer.audio(), buffer.audio())

