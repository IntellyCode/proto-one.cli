import random
from types import SimpleNamespace

import numpy as np
import pytest
from loguru import logger

from jarvis.speech.audio_player import RAMP, SAMPLE_RATE, AudioPlayer
from jarvis.speech.clause_state import ClauseState
from tests.speech.fakes import FakeStream, ImmediateLoop, RecordingBus, pull, recording_factory

BLOCK = 4
BLOCKS = (480, 480, 240, 100, 64, RAMP)
STEP_BOUND = 0.5 / (RAMP - 1) + 1e-6


def tone(value: float, n: int = BLOCK) -> np.ndarray:
    return np.full(n, value, np.float32)


def player(
    bus: RecordingBus | None = None, lead: int = 0
) -> tuple[AudioPlayer, FakeStream]:
    streams: list[FakeStream] = []
    audio_player = AudioPlayer(
        None,
        BLOCK,
        bus or RecordingBus(),
        ImmediateLoop(),
        recording_factory(streams),
        lead=lead,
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
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * RAMP + BLOCK), final=True)
    audio_player.enqueue("bridge", "b", "u", tone(1.0, 2 * RAMP + BLOCK), final=True)
    bridge = pull(stream, 2 * RAMP + BLOCK)
    assert np.all(bridge[RAMP : RAMP + BLOCK] == 1.0)
    answer = pull(stream, 2 * RAMP + BLOCK)
    assert np.all(answer[RAMP : RAMP + BLOCK] == 0.5)
    assert np.all(pull(stream, BLOCK) == 0.0)
    assert not audio_player.active()


def test_switches_lanes_at_clause_boundaries():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * RAMP + BLOCK), final=False)
    playing = pull(stream, 2 * RAMP + BLOCK)
    assert np.all(playing[RAMP : RAMP + BLOCK] == 0.5)
    audio_player.enqueue("bridge", "b", "u", tone(1.0, 2 * RAMP + BLOCK), final=True)
    assert np.all(pull(stream, BLOCK) == 0.0)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 0), final=True)
    bridge = pull(stream, 2 * RAMP + BLOCK)
    assert np.all(bridge[RAMP : RAMP + BLOCK] == 1.0)


def test_reports_fraction_played():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * BLOCK), final=True)
    audio_player.enqueue("answer", "b", "u", tone(0.5), final=True)
    pull(stream, BLOCK)
    assert audio_player.progress() == {"a": 0.5, "b": 0.0}
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    assert audio_player.progress() == {"a": 1.0, "b": 1.0}


def test_stop_empties_both_lanes_and_returns_the_clause_states():
    audio_player, stream = player()
    audio_player.enqueue("bridge", "b", "u", tone(1.0, 2 * BLOCK), final=True)
    audio_player.enqueue("answer", "a", "u", tone(0.5), final=True)
    pull(stream, BLOCK)
    assert audio_player.stop() == {
        "b": ClauseState(0.5, True, False, BLOCK / SAMPLE_RATE),
        "a": ClauseState(0.0, True, False),
    }
    assert np.all(pull(stream, BLOCK) == 0.0)
    assert not audio_player.active()
    assert audio_player.progress() == {}
    assert audio_player.stop() == {}


def test_playing_edge_fires_on_first_non_zero_samples_and_idle_on_drain():
    bus = RecordingBus()
    audio_player, stream = player(bus)
    pull(stream, BLOCK)
    audio_player.enqueue("answer", "a", "u", tone(0.0, 2 * RAMP), final=False)
    assert np.all(pull(stream, 2 * RAMP) == 0.0)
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
    audio_player.enqueue("answer", "b", "u", tone(0.5, 2 * RAMP + BLOCK), final=False)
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
    audio_player.enqueue("answer", "b", "u", tone(0.5, 2 * RAMP + BLOCK), final=False)
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    pull(stream, BLOCK)
    assert bus.edges() == [True]
    audio_player.enqueue("answer", "b", "u", tone(0.5, 0), final=True)
    pull(stream, 2 * RAMP + BLOCK)
    assert bus.edges() == [True]
    audio_player.end_utterance("u")
    pull(stream, BLOCK)
    assert bus.edges() == [True, False]


def test_stop_publishes_idle_while_playing():
    bus = RecordingBus()
    audio_player, stream = player(bus)
    audio_player.begin_utterance("u")
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * RAMP + BLOCK), final=False)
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
    assert "Clause started: clause=u-0 utt=u" in messages
    assert "Clause ended: clause=u-0 utt=u" in messages


def test_a_clause_waits_for_its_lead():
    audio_player, stream = player(lead=300)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=False)
    assert np.all(pull(stream, 256) == 0.0)
    assert audio_player.progress() == {"a": 0.0}
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=False)
    block = pull(stream, 256)
    assert block[RAMP] == 0.5


def test_a_sealed_clause_plays_below_its_lead():
    audio_player, stream = player(lead=300)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 100), final=True)
    block = pull(stream, 256)
    assert block[RAMP] == 0.5
    assert audio_player.progress() == {"a": 1.0}


def test_a_dry_clause_resumes_only_at_its_lead():
    audio_player, stream = player(lead=300)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 400), final=False)
    block = pull(stream, 512)
    assert block[400 - RAMP] == 0.5
    assert block[399] == 0.0
    assert np.all(block[400:] == 0.0)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 100), final=False)
    assert np.all(pull(stream, 256) == 0.0)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 300), final=False)
    resumed = pull(stream, 256)
    assert resumed[0] == 0.0
    assert resumed[RAMP] == 0.5


def test_a_clause_that_ran_dry_is_starved_until_it_resumes():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=False)
    pull(stream, 100)
    assert audio_player.starved() == set()
    pull(stream, 256)
    assert audio_player.starved() == {"a"}
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=False)
    pull(stream, 64)
    assert audio_player.starved() == set()


def test_states_report_the_fraction_and_the_seal_of_each_clause():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 400), final=False)
    audio_player.enqueue("answer", "b", "u", tone(0.5, 10), final=True)
    pull(stream, 100)
    assert audio_player.states() == {
        "a": ClauseState(0.25, False, False, 100 / SAMPLE_RATE),
        "b": ClauseState(0.0, True, False),
    }


def test_a_sealed_clause_that_played_every_sample_is_finished_before_its_marker_pops():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 100), final=True)
    pull(stream, 100)
    assert audio_player.states() == {"a": ClauseState(1.0, True, True)}
    assert audio_player.active()


def test_a_clause_whose_marker_played_is_finished():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 100), final=True)
    pull(stream, 101)
    assert audio_player.states() == {"a": ClauseState(1.0, True, True)}
    assert not audio_player.active()


def test_stop_clears_the_clause_states():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 400), final=False)
    pull(stream, 100)
    audio_player.stop()
    assert audio_player.states() == {}


def test_a_fade_out_split_across_blocks_plays_to_its_end():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 100), final=False)
    first = pull(stream, 92)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 500), final=False)
    second = pull(stream, 256)
    third = pull(stream, 256)
    joined = np.concatenate([first, second, third])
    assert np.abs(np.diff(joined)).max() <= 0.5 / (RAMP - 1) + 1e-6
    assert np.all(second[8:] == 0.0)
    assert third[0] == 0.0
    assert third[RAMP] == 0.5


def test_a_clause_starts_and_ends_with_a_ramp():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 400), final=True)
    block = pull(stream, 400)
    assert block[0] == 0.0
    assert block[RAMP] == 0.5
    assert block[-1] == 0.0
    assert np.max(np.abs(np.diff(block))) <= 0.5 / (RAMP - 1) + 1e-6


def test_an_unsealed_clause_keeps_its_reserve_and_fades_out_when_it_starves():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=False)
    block = pull(stream, 256)
    reserve = block[200 - RAMP : 200]
    assert np.max(np.abs(np.diff(reserve))) <= 0.5 / (RAMP - 1) + 1e-6
    assert reserve[-1] == 0.0
    assert np.all(block[200:] == 0.0)


def test_a_starved_clause_fades_back_in():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=False)
    pull(stream, 256)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=True)
    block = pull(stream, 256)
    assert block[0] == 0.0
    assert block[RAMP] == 0.5


def test_seeded_chunks_and_blocks_keep_the_ramp_and_play_every_sample_once():
    chooser = random.Random(7)
    for lead, chunks in ((7200, [20, 7680, 7680, 5000]), (0, [30, 1920, 47, 1920, 10])):
        audio_player, stream = player(lead=lead)
        pending = list(chunks)
        played = []
        while pending or audio_player.active():
            if pending and chooser.random() < 0.4:
                audio_player.enqueue("answer", "a", "u", tone(0.5, pending.pop(0)), final=False)
                if not pending:
                    audio_player.enqueue("answer", "a", "u", tone(0.0, 0), final=True)
            played.append(pull(stream, chooser.choice(BLOCKS)))
        audio = np.concatenate(played)
        runs = np.count_nonzero(np.diff((audio != 0.0).astype(int)) == 1) - 1
        assert np.max(np.abs(np.diff(audio))) <= STEP_BOUND
        assert sum(chunks) - 2 * (runs + 1) <= np.count_nonzero(audio) <= sum(chunks)


def test_a_clause_waiting_for_more_audio_reads_below_one():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 200), final=False)
    pull(stream, 256)
    assert 0.0 < audio_player.progress()["a"] < 1.0
    audio_player.enqueue("answer", "a", "u", tone(0.0, 0), final=True)
    pull(stream, 256)
    assert audio_player.progress()["a"] == 1.0


def test_a_chunk_join_plays_without_a_step():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 100), final=False)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 100), final=False)
    audio_player.enqueue("answer", "a", "u", tone(0.5, 0), final=True)
    block = pull(stream, 256)
    assert np.all(block[RAMP : 200 - RAMP] == 0.5)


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
        AudioPlayer(
            None,
            BLOCK,
            RecordingBus(),
            ImmediateLoop(),
            factory,
            lead=0,
        )
    assert [stream.closed for stream in streams] == [True]


def test_an_unsealed_clause_reports_the_seconds_it_played():
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 400), final=False)
    pull(stream, 100)
    assert audio_player.states()["a"].played_s == 100 / SAMPLE_RATE


def test_a_silence_segment_belongs_to_no_clause():
    bus = RecordingBus()
    audio_player, stream = player(bus)
    audio_player.label("b", "Second.")
    audio_player.enqueue("answer", "a", "u", tone(0.5, 8), final=True)
    audio_player.enqueue_silence("answer", np.zeros(8, np.float32))
    audio_player.enqueue("answer", "b", "u", tone(0.5, 8), final=True)
    pull(stream, 16)
    assert audio_player.states()["b"] == ClauseState(0.0, True, False, 0.0)
    assert not [event for event in bus.clauses() if event.clause_id == "b"]
    pull(stream, 8)
    started = [event for event in bus.clauses() if event.clause_id == "b"]
    assert [(event.text, event.seconds) for event in started] == [("Second.", 8 / SAMPLE_RATE)]


def test_idle_since_is_zero_while_a_lane_holds_audio_and_counts_up_once_it_drains(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("jarvis.speech.audio_player.time.monotonic", lambda: now[0])
    audio_player, stream = player()
    audio_player.enqueue("answer", "a", "u", tone(0.5, 2 * BLOCK), final=True)
    pull(stream, BLOCK)
    assert audio_player.idle_since("answer") == 0.0
    pull(stream, 2 * BLOCK)
    now[0] = 100.4
    assert audio_player.idle_since("answer") == pytest.approx(0.4)
    audio_player.enqueue("answer", "b", "u", tone(0.5, 2 * BLOCK), final=True)
    pull(stream, BLOCK)
    assert audio_player.idle_since("answer") == 0.0


def test_a_queued_silence_segment_keeps_its_lane_busy(monkeypatch):
    now = [10.0]
    monkeypatch.setattr("jarvis.speech.audio_player.time.monotonic", lambda: now[0])
    audio_player, stream = player()
    audio_player.enqueue_silence("answer", np.zeros(3 * BLOCK, np.float32))
    pull(stream, BLOCK)
    now[0] = 12.0
    pull(stream, BLOCK)
    assert audio_player.idle_since("answer") == 0.0


def test_a_block_reports_the_cue_samples_it_mixed_and_zeros_elsewhere():
    audio_player, stream = player()
    audio_player.play_cue(tone(0.25, BLOCK + 2))
    first, second = SimpleNamespace(cue=False), SimpleNamespace(cue=False)
    out = np.zeros((BLOCK, 1), np.float32)
    stream.callback(out, BLOCK, first, None)
    assert np.all(first.cue == 0.25)
    stream.callback(out, BLOCK, second, None)
    assert np.array_equal(second.cue, [0.25, 0.25, 0.0, 0.0])
    assert np.array_equal(out[:, 0], [0.25, 0.25, 0.0, 0.0])
