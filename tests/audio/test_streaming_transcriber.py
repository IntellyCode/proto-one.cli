import queue
import threading
import time
from pathlib import Path

import mlx.core as mx
import numpy as np
import pytest
from loguru import logger
from parakeet_mlx import AlignedResult, AlignedSentence, AlignedToken

from jarvis.audio import streaming_transcriber
from jarvis.audio.mic_stream import SAMPLE_RATE
from jarvis.audio.streaming_transcriber import StreamingTranscriber
from jarvis.speech import windowed_pass

CHUNK = SAMPLE_RATE // 2


def result(texts: list[str], confidences: list[float] | None = None) -> AlignedResult:
    confidences = confidences or [1.0] * len(texts)
    tokens = [
        AlignedToken(id=0, text=t, start=i * 0.5, duration=0.4, confidence=c)
        for i, (t, c) in enumerate(zip(texts, confidences, strict=True))
    ]
    text = "".join(texts)
    return AlignedResult(text=text, sentences=[AlignedSentence(text=text, tokens=tokens)])


class FakeStream:
    """`StreamingParakeet` that records its chunks and returns one word per 0.5 s of audio."""

    def __init__(self, model: "FakeModel"):
        self.model = model
        self.chunks: list[np.ndarray] = []
        self.entered = False

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *_):
        self.entered = False

    def add_audio(self, audio: mx.array):
        """Records the chunk once the model's gate is open."""
        self.model.threads.add(threading.current_thread().name)
        self.model.started.set()
        self.model.gate.wait(2.0)
        self.model.events.append("partial")
        self.chunks.append(np.array(audio.astype(mx.float32)))

    @property
    def result(self) -> AlignedResult:
        """Returns the words `w0`, `w1`, ... for the recorded audio."""
        total = sum(len(chunk) for chunk in self.chunks)
        return result([f" w{i}" for i in range(total // CHUNK)])


class FakeModel:
    """Parakeet model that records the threads it runs on; `gate` holds `add_audio`."""

    preprocessor_config = None

    def __init__(self):
        self.threads: set[str] = set()
        self.streams: list[FakeStream] = []
        self.started = threading.Event()
        self.gate = threading.Event()
        self.gate.set()
        self.events: list[str] = []
        self.stream_open_at_final = None

    def transcribe_stream(self, context_size: tuple[int, int], depth: int = 1) -> FakeStream:
        """Returns a new recorded stream."""
        stream = FakeStream(self)
        self.streams.append(stream)
        return stream

    def generate(self, mel: mx.array) -> list[AlignedResult]:
        """Returns the transcript "the quick" and records whether a stream is open."""
        self.threads.add(threading.current_thread().name)
        self.events.append("final")
        self.stream_open_at_final = any(stream.entered for stream in self.streams)
        return [result([" the", " qu", "ick"], [1.0, 0.8, 0.9])]


@pytest.fixture
def model(monkeypatch) -> FakeModel:
    model = FakeModel()

    def load(path: str) -> FakeModel:
        model.threads.add(threading.current_thread().name)
        return model

    monkeypatch.setattr(streaming_transcriber, "from_pretrained", load)
    monkeypatch.setattr(windowed_pass, "get_logmel", lambda audio, config: audio)
    return model


@pytest.fixture
def partials() -> queue.Queue:
    return queue.Queue()


@pytest.fixture
def transcriber(model, partials):
    transcriber = StreamingTranscriber(Path("models/parakeet-tdt-0.6b-v3"), 0.5, (256, 256))
    transcriber.start(
        lambda text, words, tokens, audio_end_ts: partials.put(
            (text, words, tokens, audio_end_ts)
        )
    )
    yield transcriber
    transcriber.stop()


def test_one_partial_per_fixed_length_chunk(transcriber, model, partials):
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.full(CHUNK, 0.1, dtype=np.float32))
    first = partials.get(timeout=1.0)
    transcriber.feed(np.full(CHUNK, 0.1, dtype=np.float32))
    text, words, tokens, _ = partials.get(timeout=1.0)
    assert first[0] == "w0"
    assert text == "w0 w1"
    assert [(w.text, w.start_ts) for w in words] == [("w0", 1000.0), ("w1", 1000.5)]
    assert [(t.text, t.end_ts) for t in tokens] == [(" w0", 1000.4), (" w1", 1000.9)]
    assert [len(chunk) for chunk in model.streams[0].chunks] == [CHUNK, CHUNK]
    assert partials.empty()


def test_flush_transcribes_the_tail_padded_to_a_chunk(transcriber, model, partials):
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.full(CHUNK // 2, 0.1, dtype=np.float32))
    transcriber.flush()
    transcriber.flush()
    partials.get(timeout=1.0)
    assert partials.empty()
    chunk = model.streams[0].chunks[0]
    assert len(chunk) == CHUNK
    assert chunk[: CHUNK // 2].min() == pytest.approx(0.1)
    assert not chunk[CHUNK // 2 :].any()
    assert len(model.streams[0].chunks) == 1


def test_a_partial_carries_the_end_of_the_audio_it_covers(transcriber, model, partials):
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    _, _, _, audio_end_ts = partials.get(timeout=1.0)
    assert audio_end_ts == pytest.approx(1000.5)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    _, _, _, audio_end_ts = partials.get(timeout=1.0)
    assert audio_end_ts == pytest.approx(1001.0)


def test_batch_returns_the_tokens_of_a_greedy_pass_on_the_stt_thread(transcriber, model):
    transcriber.begin("U-1", 1000.0)
    audio = np.zeros(SAMPLE_RATE, dtype=np.float32)
    tokens = transcriber.batch(audio, 2000.0).result(timeout=1.0)
    assert [(t.text, t.start_ts) for t in tokens] == [
        (" the", 2000.0),
        (" qu", 2000.5),
        ("ick", 2001.0),
    ]
    assert model.threads == {"stt"}
    assert not model.streams


def test_a_queued_batch_is_cancelled_when_a_new_generation_begins(transcriber, model, partials):
    model.gate.clear()
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    assert model.started.wait(1.0)
    future = transcriber.batch(np.zeros(SAMPLE_RATE, dtype=np.float32), 1000.0)
    transcriber.begin("U-2", 2000.0)
    model.gate.set()
    transcriber.batch(np.zeros(SAMPLE_RATE, dtype=np.float32), 2000.0).result(timeout=1.0)
    assert future.cancelled()


def test_final_is_a_batch_pass_on_the_stt_thread(transcriber, model, partials):
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    partials.get(timeout=1.0)
    final = transcriber.finish(np.zeros(SAMPLE_RATE, dtype=np.float32)).result(timeout=1.0)
    assert final.utterance_id == "U-1"
    assert final.text == "the quick"
    assert [w.text for w in final.words] == ["the", "quick"]
    assert (final.t_start, final.t_end) == (1000.0, 1001.0)
    assert final.raw_text == "the quick"
    assert [(t.text, t.start_ts, t.confidence) for t in final.tokens] == [
        (" the", 1000.0, 1.0),
        (" qu", 1000.5, 0.8),
        ("ick", 1001.0, 0.9),
    ]
    assert final.mean_confidence == pytest.approx(0.9)
    assert final.corrections == []
    assert model.stream_open_at_final is False
    assert model.threads == {"stt"}


def test_partial_jobs_queued_behind_a_final_are_dropped(transcriber, model, partials):
    model.gate.clear()
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(3 * CHUNK, dtype=np.float32))
    assert model.started.wait(1.0)
    future = transcriber.finish(np.zeros(3 * CHUNK, dtype=np.float32))
    model.gate.set()
    assert future.result(timeout=1.0).text == "the quick"
    assert len(model.streams[0].chunks) == 1
    assert partials.empty()


def test_waiting_partials_merge_into_one_pass(transcriber, model, partials):
    model.gate.clear()
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    assert model.started.wait(1.0)
    transcriber.feed(np.zeros(5 * CHUNK, dtype=np.float32))
    model.gate.set()
    first = partials.get(timeout=2.0)
    last = partials.get(timeout=2.0)
    assert first[0] == "w0"
    assert last[0] == "w0 w1 w2 w3 w4 w5"
    assert len(last[1]) == 6
    assert len(model.streams[0].chunks) == 2


def test_a_final_keeps_its_order_behind_merged_partials(transcriber, model, partials):
    model.gate.clear()
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    assert model.started.wait(1.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    future = transcriber.finish(np.zeros(SAMPLE_RATE, dtype=np.float32))
    model.gate.set()
    final = future.result(timeout=2.0)
    assert model.events == ["partial", "final"]
    assert (final.t_start, final.t_end) == (1000.0, 1001.0)
    assert final.text == "the quick"


def test_abandon_drops_the_utterance_and_the_next_one_streams_afresh(transcriber, model, partials):
    model.gate.clear()
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(2 * CHUNK, dtype=np.float32))
    assert model.started.wait(1.0)
    transcriber.abandon()
    transcriber.begin("U-2", 2000.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    model.gate.set()
    _, words, _, _ = partials.get(timeout=1.0)
    assert [(w.text, w.start_ts) for w in words] == [("w0", 2000.0)]
    assert len(model.streams) == 2
    assert not model.streams[0].entered
    assert partials.empty()


def test_stop_gives_up_on_a_blocked_worker_after_the_timeout(transcriber, model, monkeypatch):
    assert transcriber._thread.daemon
    model.gate.clear()
    transcriber.begin("U-1", 1000.0)
    transcriber.feed(np.zeros(CHUNK, dtype=np.float32))
    assert model.started.wait(1.0)
    monkeypatch.setattr(streaming_transcriber, "STOP_TIMEOUT_S", 0.1)
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    started = time.perf_counter()
    transcriber.stop()
    elapsed = time.perf_counter() - started
    logger.remove(sink)
    assert elapsed >= streaming_transcriber.STOP_TIMEOUT_S
    assert transcriber._thread.is_alive()
    assert len(warnings) == 1
    model.gate.set()


def test_stop_before_start_returns():
    transcriber = StreamingTranscriber(Path("models/parakeet-tdt-0.6b-v3"), 0.5, (256, 256))
    transcriber.stop()
    transcriber.stop()


def test_stop_twice_ends_the_stt_thread(model):
    transcriber = StreamingTranscriber(Path("models/parakeet-tdt-0.6b-v3"), 0.5, (256, 256))
    transcriber.start(lambda text, words: None)
    transcriber.stop()
    transcriber.stop()
    assert "stt" not in [thread.name for thread in threading.enumerate()]


def test_load_failure_raises_from_start(monkeypatch):
    def fail(path: str):
        raise FileNotFoundError(path)

    monkeypatch.setattr(streaming_transcriber, "from_pretrained", fail)
    transcriber = StreamingTranscriber(Path("models/missing"), 0.5, (256, 256))
    with pytest.raises(FileNotFoundError):
        transcriber.start(lambda text, words: None)
