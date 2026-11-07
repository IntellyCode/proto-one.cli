import threading
import time

import numpy as np
import pytest
import torch
from loguru import logger

from jarvis.speech import pocket_tts_engine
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
    monkeypatch.setattr(pocket_tts_engine.TTSModel, "load_model", lambda: model)
    engine = PocketTtsEngine("stuart_bell", 2)
    engine.load()
    stop = threading.Event()
    chunks = list(engine.synthesize("Hello there.", stop))
    assert model.calls == [
        ("state of stuart_bell", "Hello there.", {"frames_after_eos": 2, "stop": stop})
    ]
    assert [chunk.dtype for chunk in chunks] == [np.float32, np.float32]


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


@pytest.mark.models
@pytest.mark.parametrize(
    "text", ["Hm.", "Mm,", "Well,", "Right.", "Hm. Two questions there, really."]
)
def test_short_first_sounds_render_to_short_audio(text):
    engine = PocketTtsEngine("stuart_bell", 2)
    engine.load()
    audio = np.concatenate(list(engine.synthesize(text, threading.Event())))
    voiced = np.flatnonzero(np.abs(audio) > 0.02)
    voiced_s = (voiced[-1] - voiced[0]) / 24_000 if len(voiced) else 0.0
    logger.info("Pocket TTS {!r}: {:.2f} s, voiced {:.2f} s", text, len(audio) / 24_000, voiced_s)
    assert voiced_s > 0.05
    assert len(audio) / 24_000 < 0.6 * len(text.split()) + 1.5
