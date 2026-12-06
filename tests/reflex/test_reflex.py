import random
from datetime import datetime
from pathlib import Path

import numpy as np
from loguru import logger

from jarvis.personality.preset import reflex_path
from jarvis.reflex import Reflex
from jarvis.reflex.reflex_phrases import ReflexPhrases
from tests.fakes.owner import owner

PRESET = reflex_path(Path(__file__).parents[2] / "config", "jarvis")
LABELS = ["greeting", "presence", "silence"]


class ScriptedEmbedder:
    """Embedder that records its texts and returns one scripted vector."""

    def __init__(self, vector: list[float]):
        self.vector = np.array(vector, dtype=np.float32)
        self.texts: list[str] = []

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Records `texts` and returns the scripted vector for each."""
        self.texts += texts
        return np.stack([self.vector for _ in texts])


class ScriptedHead:
    """Head that returns a scripted label and probability."""

    def __init__(self, label: str, probability: float):
        self.result = (label, probability)

    def predict(self, vector: np.ndarray) -> tuple[str, float]:
        """Returns the scripted answer."""
        return self.result


def reflex(label: str, probability: float, hour: int = 8, named: bool = True) -> Reflex:
    person = owner()
    if not named:
        person.name = None
    return Reflex(
        ScriptedEmbedder([1.0, 0.0]),  # type: ignore[arg-type]
        ScriptedHead(label, probability),  # type: ignore[arg-type]
        ReflexPhrases(PRESET),
        person,
        lambda: datetime(2026, 12, 6, hour),
        0.6,
        random.Random(3),
    )


def test_a_greeting_above_the_threshold_gives_a_greeting_phrase_for_the_hour():
    opener = reflex("greeting", 0.9, hour=8).opener("Good morning, Jarvis.", "U-1")
    assert opener is not None
    assert opener.label == "greeting"
    assert opener.probability == 0.9
    assert opener.text in {"Good morning, Alex.", "Good morning."}


def test_the_evening_hour_gives_an_evening_greeting():
    opener = reflex("greeting", 0.9, hour=21).opener("Good evening.", "U-1")
    assert opener is not None and opener.text.startswith("Good evening")


def test_a_probability_below_the_threshold_gives_none():
    assert reflex("greeting", 0.59).opener("Good morning.", "U-1") is None


def test_the_silence_class_gives_none():
    assert reflex("silence", 0.99).opener("I was thinking about the battery and", "U-1") is None


def test_an_unknown_owner_name_drops_the_name_from_the_phrase():
    greeting = reflex("greeting", 0.9, hour=8, named=False).opener("Good morning.", "U-1")
    assert greeting is not None and greeting.text == "Good morning."
    night = reflex("good_night", 0.9, named=False).opener("Good night.", "U-1")
    assert night is not None and night.text == "Good night."


def test_the_words_are_embedded_with_the_classification_prefix():
    embedder = ScriptedEmbedder([1.0, 0.0])
    subject = Reflex(
        embedder,  # type: ignore[arg-type]
        ScriptedHead("presence", 0.9),  # type: ignore[arg-type]
        ReflexPhrases(PRESET),
        owner(),
        lambda: datetime(2026, 12, 6, 8),
        0.6,
        random.Random(3),
    )
    subject.opener("Are you there?", "U-1")
    assert embedder.texts == ["task: classification | query: Are you there?"]


def test_texts_lists_every_phrase_with_the_owner_filled():
    texts = reflex("greeting", 0.9).texts()
    assert "Good night, Alex." in texts
    assert "On it." in texts
    assert not any("{owner}" in text for text in texts)


def test_each_call_logs_the_utterance_id_and_the_judged_text():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="DEBUG")
    try:
        reflex("greeting", 0.9).opener("Good morning, Jarvis.", "U-7")
    finally:
        logger.remove(sink)
    [line] = [line for line in lines if line.startswith("Reflex:")]
    assert "utt=U-7" in line
    assert "text='Good morning, Jarvis.'" in line
    assert "class=greeting" in line
