import numpy as np
import pytest

from jarvis.speech.audio_player import AudioPlayer
from tests.speech.fakes import FakeStream, pull, recording_factory

BLOCK = 4


def tone(value: float, n: int = BLOCK) -> np.ndarray:
    return np.full(n, value, np.float32)


def player() -> tuple[AudioPlayer, FakeStream]:
    streams: list[FakeStream] = []
    audio_player = AudioPlayer(None, BLOCK, recording_factory(streams))
    return audio_player, streams[0]


def test_opens_a_24_khz_mono_stream():
    audio_player, stream = player()
    assert stream.started
    assert stream.kwargs["samplerate"] == 24_000
    assert stream.kwargs["channels"] == 1
    assert stream.kwargs["blocksize"] == BLOCK
    audio_player.close()
    assert stream.closed


def test_drains_bridge_lane_before_answer_lane():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", tone(0.5), final=True)
    audio_player.enqueue("bridge", "b", tone(1.0), final=True)
    assert np.all(pull(stream, BLOCK) == 1.0)
    assert np.all(pull(stream, BLOCK) == 0.5)
    assert np.all(pull(stream, BLOCK) == 0.0)
    assert not audio_player.active()


def test_switches_lanes_at_clause_boundaries():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", tone(0.5, 2 * BLOCK), final=False)
    assert np.all(pull(stream, BLOCK) == 0.5)
    audio_player.enqueue("bridge", "b", tone(1.0), final=True)
    assert np.all(pull(stream, BLOCK) == 0.5)
    assert np.all(pull(stream, BLOCK) == 0.0)
    audio_player.enqueue("answer", "a", tone(0.5, 0), final=True)
    assert np.all(pull(stream, BLOCK) == 1.0)


def test_reports_fraction_played():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", tone(0.5, 2 * BLOCK), final=True)
    audio_player.enqueue("answer", "b", tone(0.5), final=True)
    pull(stream, BLOCK)
    assert audio_player.progress() == {"a": 0.5, "b": 0.0}
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    assert audio_player.progress() == {"a": 1.0, "b": 1.0}


def test_stop_empties_both_lanes_and_returns_cut_clause():
    audio_player, stream = player()
    audio_player.enqueue("bridge", "b", tone(1.0, 2 * BLOCK), final=True)
    audio_player.enqueue("answer", "a", tone(0.5), final=True)
    pull(stream, BLOCK)
    assert audio_player.stop() == ("b", 0.5)
    assert np.all(pull(stream, BLOCK) == 0.0)
    assert not audio_player.active()
    assert audio_player.progress() == {}
    assert audio_player.stop() is None


class FailingStream(FakeStream):
    """Output stream whose `start` raises."""

    def start(self) -> None:
        """Raises `RuntimeError`."""
        raise RuntimeError("output device unavailable")


def test_stream_start_failure_closes_the_stream_and_raises():
    streams: list[FailingStream] = []

    def factory(**kwargs) -> FailingStream:
        streams.append(FailingStream(**kwargs))
        return streams[-1]

    with pytest.raises(RuntimeError, match="output device unavailable"):
        AudioPlayer(None, BLOCK, factory)
    assert [stream.closed for stream in streams] == [True]
