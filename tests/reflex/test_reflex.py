import random
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from loguru import logger

from jarvis.personality.preset import reflex_path
from jarvis.reflex import Reflex
from jarvis.reflex.embed_window import EmbedWindow
from jarvis.reflex.reflex_phrases import ReflexPhrases

PRESET = reflex_path(Path(__file__).parents[2] / "config", "jarvis")
LONG_WORDS = 40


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
    """Head that returns a scripted label and probability, and records the word counts."""

    def __init__(self, label: str, probability: float):
        self.labels = [label]
        self.result = (label, probability)
        self.words: list[int] = []

    def predict(self, vector: np.ndarray, words: int) -> tuple[str, float]:
        """Records `words` and returns the scripted answer."""
        self.words.append(words)
        return self.result


def reflex(
    label: str, probability: float, hour: int = 8, window: EmbedWindow | None = None
) -> Reflex:
    return Reflex(
        ScriptedEmbedder([1.0, 0.0]),  # type: ignore[arg-type]
        ScriptedHead(label, probability),  # type: ignore[arg-type]
        window or EmbedWindow(None, "tail"),
        ReflexPhrases(PRESET, LONG_WORDS),
        lambda: datetime(2026, 12, 6, hour),
        0.6,
        random.Random(3),
    )


def test_a_greeting_above_the_threshold_gives_a_greeting_phrase_for_the_hour():
    opener = reflex("greeting", 0.9, hour=8).opener("Good morning, Jarvis.", "U-1")
    assert opener is not None
    assert opener.label == "greeting"
    assert opener.probability == 0.9
    assert opener.text in {"Good morning, sir.", "Hello, sir."}


def test_the_evening_hour_gives_an_evening_greeting():
    opener = reflex("greeting", 0.9, hour=21).opener("Good evening.", "U-1")
    assert opener is not None and opener.text.startswith("Good evening")


def test_a_probability_below_the_threshold_gives_none():
    assert reflex("greeting", 0.59).opener("Good morning.", "U-1") is None


def test_a_silent_class_gives_none():
    subject = reflex("silence_unfinished", 0.99)
    assert subject.opener("I was thinking about the battery and", "U-1") is None


def test_a_head_class_without_a_preset_entry_is_refused():
    with pytest.raises(ValueError, match="nonsense"):
        Reflex(
            ScriptedEmbedder([1.0, 0.0]),  # type: ignore[arg-type]
            ScriptedHead("nonsense", 0.9),  # type: ignore[arg-type]
            EmbedWindow(None, "tail"),
            ReflexPhrases(PRESET, LONG_WORDS),
            lambda: datetime(2026, 12, 6, 8),
            0.6,
            random.Random(3),
        )


def test_an_utterance_at_the_long_word_count_draws_the_long_phrase():
    text = " ".join(["word"] * LONG_WORDS)
    opener = reflex("deep_question", 0.9).opener(text, "U-1")
    assert opener is not None
    assert opener.text == "That's a lot to think through, sir. Give me a moment."


def test_an_utterance_below_the_long_word_count_draws_the_short_phrase():
    text = " ".join(["word"] * (LONG_WORDS - 1))
    opener = reflex("deep_question", 0.9).opener(text, "U-1")
    assert opener is not None and opener.text == "Hmm, let me think, sir."


def test_the_words_are_embedded_with_the_classification_prefix():
    embedder = ScriptedEmbedder([1.0, 0.0])
    subject = Reflex(
        embedder,  # type: ignore[arg-type]
        ScriptedHead("presence_check", 0.9),  # type: ignore[arg-type]
        EmbedWindow(None, "tail"),
        ReflexPhrases(PRESET, LONG_WORDS),
        lambda: datetime(2026, 12, 6, 8),
        0.6,
        random.Random(3),
    )
    subject.opener("Are you there?", "U-1")
    assert embedder.texts == ["task: classification | query: Are you there?"]


def test_the_embedded_text_is_the_window_and_the_head_reads_the_whole_word_count():
    embedder = ScriptedEmbedder([1.0, 0.0])
    head = ScriptedHead("presence_check", 0.9)
    subject = Reflex(
        embedder,  # type: ignore[arg-type]
        head,  # type: ignore[arg-type]
        EmbedWindow(2, "tail"),
        ReflexPhrases(PRESET, LONG_WORDS),
        lambda: datetime(2026, 12, 6, 8),
        0.6,
        random.Random(3),
    )
    subject.opener("one two three four five", "U-1")
    assert embedder.texts == ["task: classification | query: four five"]
    assert head.words == [5]


def test_texts_lists_every_phrase_once_with_sir_and_no_placeholder():
    texts = reflex("greeting", 0.9).texts()
    assert "Good night, sir." in texts
    assert "On it, sir." in texts
    assert len(texts) == len(set(texts))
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
