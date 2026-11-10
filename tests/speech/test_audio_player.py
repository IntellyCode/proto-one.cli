import numpy as np
import pytest
from loguru import logger

from jarvis.speech.audio_player import AudioPlayer
from tests.speech.fakes import FakeStream, ImmediateLoop, RecordingBus, pull, recording_factory

BLOCK = 4


def tone(value: float, n: int = BLOCK) -> np.ndarray:
    return np.full(n, value, np.float32)


def player(bus: RecordingBus | None = None) -> tuple[AudioPlayer, FakeStream]:
    streams: list[FakeStream] = []
    audio_player = AudioPlayer(
        None, BLOCK, bus or RecordingBus(), ImmediateLoop(), recording_factory(streams)
    )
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
    audio_player.enqueue("answer", "a", "u", tone(0.5), final=True)
    audio_player.enqueue("bridge", "b", "u", tone(1.0), final=True)
    assert np.all(pull(stream, BLOCK) == 1.0)
    assert np.all(pull(stream, BLOCK) == 0.5)
    assert np.all(pull(stream, BLOCK) == 0.0)
    assert not audio_player.active()


def test_switches_lanes_at_clause_boundaries():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * BLOCK), final=False)
    assert np.all(pull(stream, BLOCK) == 0.5)
    audio_player.enqueue("bridge", "b", "u", tone(1.0), final=True)
    assert np.all(pull(stream, BLOCK) == 0.5)
    assert np.all(pull(stream, BLOCK) == 0.0)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 0), final=True)
    assert np.all(pull(stream, BLOCK) == 1.0)


def test_reports_fraction_played():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * BLOCK), final=True)
    audio_player.enqueue("answer", "b", "u", tone(0.5), final=True)
    pull(stream, BLOCK)
    assert audio_player.progress() == {"a": 0.5, "b": 0.0}
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    assert audio_player.progress() == {"a": 1.0, "b": 1.0}


def test_stop_empties_both_lanes_and_returns_cut_clause():
    audio_player, stream = player()
    audio_player.enqueue("bridge", "b", "u", tone(1.0, 2 * BLOCK), final=True)
    audio_player.enqueue("answer", "a", "u", tone(0.5), final=True)
    pull(stream, BLOCK)
    assert audio_player.stop() == ("b", 0.5)
    assert np.all(pull(stream, BLOCK) == 0.0)
    assert not audio_player.active()
    assert audio_player.progress() == {}
    assert audio_player.stop() is None


def test_playing_edge_fires_on_first_non_zero_samples_and_idle_on_drain():
    bus = RecordingBus()
    audio_player, stream = player(bus)
    pull(stream, BLOCK)
    audio_player.enqueue("answer", "a", "u", tone(0.0), final=False)
    pull(stream, BLOCK)
    assert bus.edges() == []
    audio_player.enqueue("answer", "a", "u", tone(0.5), final=True)
    pull(stream, BLOCK)
    assert bus.edges() == [True]
    assert bus.events[0].utterance_id == "u"
    pull(stream, BLOCK)
    assert bus.edges() == [True, False]
    pull(stream, BLOCK)
    assert bus.edges() == [True, False]


def test_a_clause_start_publishes_its_text_and_its_seconds_once_the_clause_is_complete():
    bus = RecordingBus()
    audio_player, stream = player(bus)
    audio_player.label("a", "First clause.")
    audio_player.label("b", "Second clause.")
    audio_player.enqueue("answer", "a", "u", tone(0.5, 24_000), final=True)
    audio_player.enqueue("answer", "b", "u", tone(0.5), final=False)
    pull(stream, BLOCK)
    first = bus.clauses()[0]
    assert (first.utterance_id, first.clause_id, first.text) == ("u", "a", "First clause.")
    assert first.seconds == 1.0
    pull(stream, 24_000)
    second = bus.clauses()[1]
    assert (second.clause_id, second.text, second.seconds) == ("b", "Second clause.", None)


def test_edges_stay_quiet_during_a_synthesis_gap():
    bus = RecordingBus()
    audio_player, stream = player(bus)
    audio_player.begin_utterance("u")
    audio_player.enqueue("answer", "a", "u", tone(0.5), final=True)
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    assert bus.edges() == [True]
    audio_player.enqueue("answer", "b", "u", tone(0.5, 2 * BLOCK), final=False)
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    assert bus.edges() == [True]
    audio_player.enqueue("answer", "b", "u", tone(0.5, 0), final=True)
    pull(stream, BLOCK)
    assert bus.edges() == [True]
    audio_player.end_utterance("u")
    pull(stream, BLOCK)
    assert bus.edges() == [True, False]


def test_stop_publishes_idle_while_playing():
    bus = RecordingBus()
    audio_player, stream = player(bus)
    audio_player.begin_utterance("u")
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * BLOCK), final=False)
    pull(stream, BLOCK)
    audio_player.stop()
    assert bus.edges() == [True, False]
    pull(stream, BLOCK)
    assert bus.edges() == [True, False]


def test_logs_clause_start_and_end_with_the_utterance_id():
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]))
    try:
        audio_player, stream = player()
        audio_player.enqueue("answer", "u-0", "u", tone(0.5), final=True)
        pull(stream, BLOCK)
        pull(stream, BLOCK)
    finally:
        logger.remove(sink)
    assert "Clause u-0 of utterance u started" in messages
    assert "Clause u-0 of utterance u ended" in messages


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
        AudioPlayer(None, BLOCK, RecordingBus(), ImmediateLoop(), factory)
    assert [stream.closed for stream in streams] == [True]
