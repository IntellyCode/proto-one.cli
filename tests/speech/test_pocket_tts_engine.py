import threading
import time

import numpy as np
import pocket_tts
import pytest
import torch
from loguru import logger

from jarvis.speech.pocket_tts_engine import PocketTtsEngine

SENTENCE = "Let me check your calendar and get back to you in a moment."


class FakeModel:
    """Records each `generate_audio_stream` call and yields two zero chunks."""

    def __init__(self):
        self.calls: list[tuple[object, str, dict]] = []

    def get_state_for_audio_prompt(self, voice: str) -> str:
        """Returns a voice state naming `voice`."""
        return f"state of {voice}"

    def generate_audio_stream(self, state, text, **kwargs):
        """Records the call and yields two 480-sample zero tensors."""
        self.calls.append((state, text, kwargs))
        yield from (torch.zeros(480), torch.zeros(480))


def test_synthesize_passes_frames_after_eos_to_the_model(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(pocket_tts.TTSModel, "load_model", lambda: model)
    engine = PocketTtsEngine("stuart_bell", 2)
    engine.load()
    stop = threading.Event()
    chunks = list(engine.synthesize("Hello there.", stop))
    assert model.calls == [
        ("state of stuart_bell", "Hello there.", {"frames_after_eos": 2, "stop": stop})
    ]
    assert [chunk.dtype for chunk in chunks] == [np.float32, np.float32]


def _synthesize(monkeypatch, chunks):
    model = FakeModel()
    model.generate_audio_stream = lambda state, text, **kwargs: iter(chunks)
    monkeypatch.setattr(pocket_tts.TTSModel, "load_model", lambda: model)
    engine = PocketTtsEngine("stuart_bell", 2)
    engine.load()
    return list(engine.synthesize("Hi.", threading.Event()))


def test_clause_starts_20_ms_before_the_first_loud_sample(monkeypatch):
    noise = torch.full((7200,), 0.001)
    tone = torch.full((2400,), 0.2)
    chunks = _synthesize(monkeypatch, [noise[:3000], noise[3000:], tone[:1000], tone[1000:]])
    audio = np.concatenate(chunks)
    assert len(audio) == 480 + 2400
    assert audio[479] == pytest.approx(0.001)
    assert audio[480] == pytest.approx(0.2)


def test_quiet_clause_is_unchanged(monkeypatch):
    quiet = [torch.full((480,), 0.001), torch.full((480,), 0.001)]
    chunks = _synthesize(monkeypatch, quiet)
    assert [len(chunk) for chunk in chunks] == [480, 480]


@pytest.mark.models
def test_synthesizes_a_sentence_and_stops_mid_way():
    engine = PocketTtsEngine("stuart_bell", 2)
    engine.load()
    full = np.concatenate(list(engine.synthesize(SENTENCE, threading.Event())))
    stop = threading.Event()
    started = time.perf_counter()
    chunks = engine.synthesize(SENTENCE, stop)
    first = next(chunks)
    first_audio_s = time.perf_counter() - started
    second = next(chunks)
    stop.set()
    stopped = time.perf_counter()
    rest = list(chunks)
    stop_s = time.perf_counter() - stopped
    played = len(first) + len(second) + sum(len(chunk) for chunk in rest)
    logger.info(
        "Pocket TTS first audio {:.3f} s, stop {:.3f} s, {} of {} samples",
        first_audio_s,
        stop_s,
        played,
        len(full),
    )
    assert first.dtype == np.float32
    assert first.ndim == 1
    assert played < len(full)
    assert first_audio_s < 1.0
    assert stop_s < 0.5
