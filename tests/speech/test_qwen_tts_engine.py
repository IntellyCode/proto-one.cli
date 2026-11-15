import threading

import mlx.core as mx
import mlx_audio.tts.utils
import numpy as np
import pytest
import soundfile
from loguru import logger

from jarvis.config.tts_config import TtsConfig
from jarvis.speech.qwen_tts_engine import LANGUAGE, WARM_TEXT, QwenTtsEngine


@pytest.fixture(autouse=True)
def mlx_memory(monkeypatch: pytest.MonkeyPatch):
    """Answers the MLX memory reads with fixed values."""
    active = iter([1_000_000_000, 2_500_000_000])
    monkeypatch.setattr(mx, "get_active_memory", lambda: next(active))
    monkeypatch.setattr(mx, "get_peak_memory", lambda: 3_000_000_000)


class FakeResult:
    """A generation result carrying one chunk of zeros."""

    def __init__(self, samples: int):
        self.audio = mx.zeros((samples,))


class FakeModel:
    """Records each `generate` call, yields one result per chunk and counts its close."""

    sample_rate = 24_000

    def __init__(self, chunks: tuple[int, ...] = (480,)):
        self.chunks = chunks
        self.calls: list[dict] = []
        self.closed = 0

    def generate(self, **kwargs):
        """Records the call, yields one result per chunk and counts its close."""
        self.calls.append(kwargs)
        try:
            for samples in self.chunks:
                yield FakeResult(samples)
        finally:
            self.closed += 1


def qwen_config(base_config, tmp_path) -> TtsConfig:
    voices = tmp_path / "voices"
    voices.mkdir()
    soundfile.write(voices / "jarvis.wav", np.zeros(44_100, np.float32), 44_100)
    (voices / "jarvis.txt").write_text("Reference words.\n")
    return base_config.tts.model_copy(
        update={"engine": "qwen", "voices_dir": voices, "qwen_voice": "jarvis"}
    )


def test_load_prepares_the_reference_once_and_warms_up(base_config, tmp_path, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    config = qwen_config(base_config, tmp_path)

    QwenTtsEngine(config).load()

    assert len(model.calls) == 1
    call = model.calls[0]
    assert call["text"] == WARM_TEXT
    assert isinstance(call["ref_audio"], mx.array)
    assert abs(call["ref_audio"].size - 24_000) <= 1
    assert call["ref_text"] == "Reference words."


def test_load_logs_the_memory_the_peak_and_the_warm_up_factor(
    base_config, tmp_path, monkeypatch
):
    model = FakeModel()
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    config = qwen_config(base_config, tmp_path)
    engine = QwenTtsEngine(config)
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]))
    try:
        engine.load()
        list(engine.synthesize("Another line.", threading.Event()))
    finally:
        logger.remove(sink)

    loaded = [line for line in messages if line.startswith("Qwen3-TTS small loaded from")]
    assert len(loaded) == 1
    assert "1.50 GB of MLX memory" in loaded[0]
    assert "peak 3.00 GB" in loaded[0]
    assert "warm-up real-time factor" in loaded[0]
    first = [line for line in messages if line.startswith("Qwen3-TTS first clause:")]
    assert len(first) == 1


def test_the_first_clause_after_load_logs_once(base_config, tmp_path, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    config = qwen_config(base_config, tmp_path)
    engine = QwenTtsEngine(config)
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]))
    try:
        engine.load()
        after_load = [line for line in messages if line.startswith("Qwen3-TTS first clause")]
        list(engine.synthesize("Another line.", threading.Event()))
    finally:
        logger.remove(sink)

    assert after_load == []
    first = [line for line in messages if line.startswith("Qwen3-TTS first clause")]
    assert len(first) == 1


def test_load_reads_the_named_voice_from_the_folder(base_config, tmp_path, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    voices = tmp_path / "voices"
    voices.mkdir()
    samples = 0.1 * np.sin(2 * np.pi * 440 * np.arange(24_000) / 24_000)
    soundfile.write(voices / "maya.wav", samples.astype(np.float32), 24_000)
    (voices / "maya.txt").write_text("Hello there.\n")
    config = base_config.tts.model_copy(
        update={"engine": "qwen", "voices_dir": voices, "qwen_voice": "maya"}
    )
    engine = QwenTtsEngine(config)

    engine.load()
    model.calls.clear()
    list(engine.synthesize("Another line.", threading.Event()))

    call = model.calls[0]
    assert call["ref_audio"].size == 24_000
    assert call["ref_text"] == "Hello there."


def test_synthesize_streams_float32_mono_chunks(base_config, tmp_path, monkeypatch):
    model = FakeModel((480, 480))
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    config = qwen_config(base_config, tmp_path)
    engine = QwenTtsEngine(config)
    engine.load()
    model.calls.clear()

    chunks = list(engine.synthesize("Hello there.", threading.Event()))

    assert [chunk.dtype for chunk in chunks] == [np.float32, np.float32]
    assert [chunk.shape for chunk in chunks] == [(480,), (480,)]
    call = model.calls[0]
    assert call["stream"] is True
    assert call["streaming_interval"] == 0.32
    assert call["lang_code"] == LANGUAGE


def test_a_clause_with_no_audio_logs_nothing(base_config, tmp_path, monkeypatch):
    model = FakeModel((480,))
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    engine = QwenTtsEngine(qwen_config(base_config, tmp_path))
    engine.load()
    model.chunks = ()
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]))
    try:
        assert list(engine.synthesize("A line.", threading.Event())) == []
    finally:
        logger.remove(sink)
    assert messages == []


def test_a_warm_up_with_no_audio_raises(base_config, tmp_path, monkeypatch):
    model = FakeModel(())
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    config = qwen_config(base_config, tmp_path)

    with pytest.raises(ValueError, match="the Qwen warm-up produced no audio"):
        QwenTtsEngine(config).load()


def test_a_set_stop_ends_at_the_next_chunk_and_closes_the_stream(
    base_config, tmp_path, monkeypatch
):
    model = FakeModel((480, 480))
    monkeypatch.setattr(mlx_audio.tts.utils, "load_model", lambda path: model)
    config = qwen_config(base_config, tmp_path)
    engine = QwenTtsEngine(config)
    engine.load()
    model.closed = 0
    stop = threading.Event()

    chunks = engine.synthesize("Hello there.", stop)
    first = next(chunks)
    stop.set()
    rest = list(chunks)

    assert first.shape == (480,)
    assert rest == []
    assert model.closed == 1
