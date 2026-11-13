import threading

import mlx.core as mx
import mlx_audio.tts.utils
import numpy as np
import soundfile

from jarvis.config.tts_config import TtsConfig
from jarvis.speech.qwen_tts_engine import LANGUAGE, WARM_TEXT, QwenTtsEngine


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
    reference = tmp_path / "ref.wav"
    soundfile.write(reference, np.zeros(44_100, np.float32), 44_100)
    return base_config.tts.model_copy(update={"engine": "qwen", "qwen_reference": reference})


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
    assert call["ref_text"] == config.qwen_reference_text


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
