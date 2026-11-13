from concurrent.futures import Future
from pathlib import Path

import numpy as np
import pytest

from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.audio.muted_name_search import MutedNameSearch
from jarvis.audio.utterance_buffer import UtteranceBuffer
from jarvis.audio.vad_hysteresis import VadHysteresis
from jarvis.config import JarvisConfig
from jarvis.contracts import NameHeard, NameHit, Token

ROOT = Path(__file__).parents[2]
BLOCK_S = BLOCK_SIZE / SAMPLE_RATE
SPEECH = np.full(BLOCK_SIZE, 0.9, dtype=np.float32)
SILENCE = np.zeros(BLOCK_SIZE, dtype=np.float32)
T0 = 1000.0
NAME = [Token(text=" Jarvis", start_ts=T0, end_ts=T0 + 0.4, confidence=1.0)]
OTHER = [Token(text=" hello", start_ts=T0, end_ts=T0 + 0.4, confidence=1.0)]


class FakeVad:
    """`VadModel` whose probability is the peak amplitude of the block."""

    def probability(self, block: np.ndarray) -> float:
        """Returns the peak absolute sample of `block`."""
        return float(np.abs(block).max())


class FakeBus:
    """`EventBus` that keeps what is published."""

    def __init__(self):
        self.events = []

    def publish(self, event):
        """Keeps `event`."""
        self.events.append(event)


class FakeGate:
    """`NameGate` that hits on the `NAME` tokens and records the passes it hears."""

    def __init__(self):
        self.sources: list[str] = []
        self.resets = 0

    def match(self, tokens: list[Token], source: str = "streaming") -> NameHit | None:
        """Returns a hit at the first token for `NAME`, otherwise None."""
        self.sources.append(source)
        if tokens != NAME:
            return None
        return NameHit(
            token="Jarvis",
            start_ts=T0,
            end_ts=T0 + 0.4,
            sentence_start_ts=T0,
            keep_start_ts=T0 - 0.3,
            confidence=1.0,
        )

    def match_new(self, tokens: list[Token], source: str = "streaming") -> NameHit | None:
        """Matches the whole list, as the growing partial of a test segment."""
        return self.match(tokens, source)

    def reset(self):
        """Counts a new muted segment."""
        self.resets += 1


class FakeTranscriber:
    """`StreamingTranscriber` that records its calls and hands out batch futures."""

    def __init__(self):
        self.began: list[tuple[str, float]] = []
        self.fed: list[np.ndarray] = []
        self.flushed = 0
        self.batches: list[tuple[np.ndarray, float, Future[list[Token]]]] = []

    def begin(self, utterance_id: str, start_ts: float):
        """Records the generation start."""
        self.began.append((utterance_id, start_ts))

    def feed(self, audio: np.ndarray):
        """Records the audio."""
        self.fed.append(audio)

    def flush(self):
        """Counts the call."""
        self.flushed += 1

    def batch(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: tuple[tuple[float, float], ...] = (),
    ) -> Future[list[Token]]:
        """Records the pass and returns its pending future."""
        future: Future[list[Token]] = Future()
        self.batches.append((audio, start_ts, future))
        return future


class LengthTranscriber(FakeTranscriber):
    """`FakeTranscriber` that records the sample count fed per generation."""

    def __init__(self):
        super().__init__()
        self.lengths: list[list[int]] = []

    def begin(self, utterance_id: str, start_ts: float):
        """Records the generation start and opens a length list for it."""
        super().begin(utterance_id, start_ts)
        self.lengths.append([])

    def feed(self, audio: np.ndarray):
        """Records the sample count."""
        self.lengths[-1].append(len(audio))


class Run:
    """A `MutedNameSearch` fed block by block from a clock starting at `T0`."""

    def __init__(self, transcriber: FakeTranscriber | None = None):
        config = JarvisConfig.load(ROOT / "config" / "jarvis.yaml")
        self.listen = config.listen
        self.preroll_s = config.listen.preroll_s
        self.bus = FakeBus()
        self.gate = FakeGate()
        self.transcriber = FakeTranscriber() if transcriber is None else transcriber
        self.search = MutedNameSearch(
            config.audio,
            config.listen,
            self.bus,
            UtteranceBuffer(config.audio.pre_roll_ms, config.listen.wake_window_s),
            self.transcriber,
            FakeVad(),
            VadHysteresis(config.audio.vad_start, config.audio.vad_stop),
            lexicon=None,
        )
        self.search._gate = self.gate
        self.index = 0

    def play(self, block: np.ndarray, seconds: float):
        """Feeds `block` for `seconds` of blocks."""
        for _ in range(round(seconds / BLOCK_S)):
            self.search.feed(block, T0 + self.index * BLOCK_S, 0.0)
            self.index += 1

    def close_segment(self):
        """Plays one spoken segment followed by a pause that closes it."""
        self.play(SILENCE, 1.5)
        self.play(SPEECH, 0.5)
        self.play(SILENCE, 1.5)

    def name_heard(self) -> list[NameHeard]:
        """Returns the `NameHeard` events published so far."""
        return [event for event in self.bus.events if isinstance(event, NameHeard)]


@pytest.fixture
def run() -> Run:
    return Run()


def test_the_transcription_starts_a_preroll_before_the_onset(run):
    run.play(SILENCE, 2.0)
    onset = T0 + run.index * BLOCK_S
    run.play(SPEECH, 0.5)
    ((_, start_ts),) = run.transcriber.began
    assert start_ts == pytest.approx(onset - run.preroll_s)
    assert len(run.transcriber.fed[0]) == round(run.preroll_s * SAMPLE_RATE) + 2 * BLOCK_SIZE


def test_a_pause_under_the_limit_keeps_one_segment(run):
    run.play(SILENCE, 1.5)
    run.play(SPEECH, 0.5)
    run.play(SILENCE, 0.6)
    run.play(SPEECH, 0.5)
    assert len(run.transcriber.began) == 1
    assert run.transcriber.flushed == 0
    assert run.transcriber.batches == []
    pause_blocks = [block for block in run.transcriber.fed[1:] if not block.any()]
    assert len(pause_blocks) == round(0.6 / BLOCK_S)


def test_a_pause_at_the_limit_closes_the_segment_with_a_tail_flush(run):
    run.play(SILENCE, 1.5)
    run.play(SPEECH, 0.5)
    run.play(SILENCE, 0.9)
    assert run.transcriber.flushed == 0
    run.play(SILENCE, 0.5)
    assert run.transcriber.flushed == 1
    fed = len(run.transcriber.fed)
    run.play(SILENCE, 0.5)
    assert len(run.transcriber.fed) == fed
    assert run.transcriber.flushed == 1


def test_speech_after_a_closed_segment_begins_a_new_generation(run):
    run.play(SILENCE, 1.5)
    run.play(SPEECH, 0.5)
    run.play(SILENCE, 1.5)
    run.play(SPEECH, 0.5)
    assert len(run.transcriber.began) == 2
    assert run.transcriber.began[0][0] != run.transcriber.began[1][0]


def test_a_closed_segment_queues_one_batch_pass_on_its_whole_audio(run):
    run.close_segment()
    ((audio, start_ts, _),) = run.transcriber.batches
    assert start_ts == run.transcriber.began[0][1]
    assert len(audio) >= round((0.5 + 0.5 + run.preroll_s) * SAMPLE_RATE)


def test_a_long_segment_batch_starts_at_its_oldest_retained_sample(run):
    run.play(SILENCE, 1.5)
    run.play(SPEECH, 30)
    run.play(SILENCE, 32 * BLOCK_S)
    ((audio, start_ts, _),) = run.transcriber.batches
    assert start_ts > run.transcriber.began[0][1]
    assert start_ts == run.search._buffer.first_ts
    close_end = T0 + run.index * BLOCK_S
    assert len(audio) / SAMPLE_RATE == pytest.approx(close_end - start_ts, abs=BLOCK_S)


def test_a_batch_hit_reopens_the_segment_like_a_streaming_hit(run):
    run.close_segment()
    run.transcriber.batches[0][2].set_result(NAME)
    run.play(SILENCE, BLOCK_S)
    (heard,) = run.name_heard()
    assert heard.hit.keep_start_ts == T0 - 0.3
    assert run.gate.sources == ["batch"]
    assert run.transcriber.began[-1] == (heard.utterance_id, T0 - 0.3)


def test_a_batch_without_the_name_keeps_the_gate_closed(run):
    run.close_segment()
    run.transcriber.batches[0][2].set_result(OTHER)
    run.play(SILENCE, BLOCK_S)
    assert run.name_heard() == []
    assert run.gate.sources == ["batch"]


def test_a_pending_batch_waits_for_its_result(run):
    run.close_segment()
    run.play(SILENCE, 0.5)
    assert run.name_heard() == []
    assert run.gate.sources == []


def test_a_streaming_hit_discards_the_batch_of_its_segment(run):
    run.close_segment()
    run.search.hear(NAME)
    run.transcriber.batches[0][2].set_result(NAME)
    run.play(SILENCE, 2 * BLOCK_S)
    assert len(run.name_heard()) == 1
    assert run.gate.sources == ["streaming"]


def test_a_batch_that_arrives_after_the_next_segment_began_is_discarded(run):
    run.close_segment()
    run.play(SPEECH, 0.5)
    run.transcriber.batches[0][2].set_result(NAME)
    run.play(SPEECH, BLOCK_S)
    assert run.name_heard() == []
    assert run.gate.sources == []


def test_a_cancelled_or_failed_batch_changes_nothing(run):
    run.close_segment()
    run.transcriber.batches[0][2].cancel()
    run.play(SILENCE, BLOCK_S)
    run.close_segment()
    run.transcriber.batches[1][2].set_exception(RuntimeError("model"))
    run.play(SILENCE, BLOCK_S)
    assert run.name_heard() == []
    assert run.gate.sources == []


def test_ten_minutes_of_unbroken_speech_stay_inside_the_window():
    run = Run(LengthTranscriber())
    window_s, back_s = run.listen.muted_window_s, run.listen.wake_back_s
    run.play(SILENCE, 1.5)
    run.play(SPEECH, 600)
    for lengths in run.transcriber.lengths:
        assert sum(lengths) <= (window_s + 2 * BLOCK_S) * SAMPLE_RATE
    assert len(run.transcriber.lengths) >= 600 // (window_s - back_s)
    starts = run.transcriber.began
    for previous, current in zip(starts, starts[1:], strict=False):
        assert current[1] == pytest.approx(previous[1] + window_s - back_s, abs=BLOCK_S)
    assert len(run.search._buffer.slice(0.0)) <= (
        run.listen.wake_window_s + BLOCK_S
    ) * SAMPLE_RATE
    for audio, _, _ in run.transcriber.batches:
        assert len(audio) <= (run.listen.wake_window_s + BLOCK_S) * SAMPLE_RATE


def test_a_roll_keeps_the_utterance_id_and_its_batch(run):
    run.play(SPEECH, 125)
    ((_, _, _),) = run.transcriber.batches
    assert len(run.transcriber.began) == 2
    assert run.transcriber.began[1][0] == run.transcriber.began[0][0]
    assert run.search._batch[0] == run.transcriber.began[0][0]


def test_a_name_in_the_overlap_wakes_once(run):
    run.play(SPEECH, 125)
    ((_, _, future),) = run.transcriber.batches
    run.search.hear(NAME)
    assert len(run.name_heard()) == 1
    run.search.hear(NAME)
    assert len(run.name_heard()) == 1
    future.set_result(NAME)
    run.play(SPEECH, BLOCK_S)
    assert len(run.name_heard()) == 1
