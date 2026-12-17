import random
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from loguru import logger

from jarvis.memory.embedder import CLASSIFICATION
from jarvis.personality.preset import reflex_path
from jarvis.reflex import Reflex
from jarvis.reflex.reflex import GATE_LABELS
from jarvis.reflex.reflex_features import DIMENSIONS, EMBEDDING, ReflexFeatures
from jarvis.reflex.reflex_input import ReflexInput
from jarvis.reflex.reflex_phrases import ReflexPhrases

PRESET = reflex_path(Path(__file__).parents[2] / "config", "jarvis")
LONG_WORDS = 40
LABELS = ReflexPhrases(PRESET, LONG_WORDS).labels


class ScriptedEmbedder:
    """Embedder that records its texts and returns one scripted vector per text."""

    def __init__(self, value: float = 1.0):
        self.vector = np.full(EMBEDDING, value, dtype=np.float32)
        self.texts: list[str] = []

    async def embed(self, texts: list[str]) -> np.ndarray:
        """Records `texts` and returns the scripted vector for each."""
        self.texts += texts
        return np.stack([self.vector for _ in texts])


class ScriptedHead:
    """Head that returns scripted probabilities over its labels and counts its calls."""

    def __init__(self, labels: list[str], probabilities: dict[str, float]):
        self.labels = labels
        self.result = np.array([probabilities.get(label, 0.0) for label in labels])
        self.calls = 0

    def probabilities(self, vector: np.ndarray) -> np.ndarray:
        """Counts the call and returns the scripted probabilities."""
        self.calls += 1
        return self.result


def reflex(
    speak: float,
    classes: dict[str, float],
    hour: int = 8,
) -> Reflex:
    gate = ScriptedHead(GATE_LABELS, {"speak": speak, "silence": 1.0 - speak})
    return Reflex(
        ScriptedEmbedder(),  # type: ignore[arg-type]
        gate,  # type: ignore[arg-type]
        ScriptedHead(LABELS, classes),  # type: ignore[arg-type]
        ReflexInput("Jarvis", []),
        ReflexFeatures(),
        ReflexPhrases(PRESET, LONG_WORDS),
        lambda: datetime(2026, 12, 6, hour),
        0.6,
        0.4,
        random.Random(3),
    )


async def test_a_gate_below_its_threshold_gives_none_without_consulting_the_class_head():
    subject = reflex(0.59, {"greeting": 1.0})
    assert await subject.opener("Good morning.", None, "U-1") is None


async def test_a_gate_at_its_threshold_passes_to_the_class_head():
    opener = await reflex(0.6, {"greeting": 0.9}).opener("Good morning, Jarvis.", None, "U-1")
    assert opener is not None and opener.text in {"Good morning, sir.", "Hello, sir."}


async def test_a_class_at_or_above_the_class_threshold_plays_its_phrase_for_the_hour():
    opener = await reflex(0.9, {"greeting": 0.9}, hour=21).opener("Good evening.", None, "U-1")
    assert opener is not None
    assert opener.label == "greeting"
    assert opener.probability == pytest.approx(1.0)
    assert opener.text in {"Good evening, sir.", "Hello, sir."}


async def test_a_class_below_the_class_threshold_plays_the_family_fallback_of_the_leading_family():
    classes = {"task_action": 0.2, "task_lookup": 0.2, "greeting": 0.3, "statement": 0.3}
    opener = await reflex(0.9, classes).opener("Open my calendar and", None, "U-1")
    assert opener is not None
    assert opener.text == "One moment, sir."
    assert opener.label == "greeting"
    assert opener.probability == pytest.approx(0.3)


async def test_the_fallback_of_the_now_family_plays_when_it_leads():
    classes = {"statement": 0.35, "praise": 0.3, "greeting": 0.35}
    opener = await reflex(0.9, classes).opener("I think that", None, "U-1")
    assert opener is not None and opener.text == "Mm, I see, sir."


async def test_the_class_probability_is_renormalised_over_the_speaking_classes():
    classes = {"silence_unfinished": 0.5, "greeting": 0.25, "reminder": 0.25}
    opener = await reflex(0.9, classes).opener("Good morning, and", None, "U-1")
    assert opener is not None
    assert opener.label == "greeting"
    assert opener.probability == pytest.approx(0.5)
    assert opener.text in {"Good morning, sir.", "Hello, sir."}


async def test_a_silent_top_class_gives_a_speaking_class_on_the_renormalised_weights():
    classes = {"silence_unfinished": 0.9, "greeting": 0.1}
    opener = await reflex(0.9, classes).opener("Hello", None, "U-1")
    assert opener is not None and opener.label == "greeting"


async def test_an_utterance_at_the_long_word_count_draws_the_long_phrase():
    text = " ".join(["word"] * LONG_WORDS)
    opener = await reflex(0.9, {"deep_question": 0.9}).opener(text, None, "U-1")
    assert opener is not None
    assert opener.text == "That's a lot to think through, sir. Give me a moment."


async def test_an_utterance_below_the_long_word_count_draws_the_short_phrase():
    text = " ".join(["word"] * (LONG_WORDS - 1))
    opener = await reflex(0.9, {"deep_question": 0.9}).opener(text, None, "U-1")
    assert opener is not None and opener.text == "Hmm, let me think, sir."


async def test_one_embed_call_holds_the_previous_line_first_and_the_user_segments_after_it():
    embedder = ScriptedEmbedder()
    subject = Reflex(
        embedder,  # type: ignore[arg-type]
        ScriptedHead(GATE_LABELS, {"speak": 0.0}),  # type: ignore[arg-type]
        ScriptedHead(LABELS, {}),  # type: ignore[arg-type]
        ReflexInput("Jarvis", []),
        ReflexFeatures(),
        ReflexPhrases(PRESET, LONG_WORDS),
        lambda: datetime(2026, 12, 6, 8),
        0.6,
        0.4,
        random.Random(3),
    )
    await subject.opener("Hello there. Open my calendar and", "Good morning, sir.", "U-1")
    assert embedder.texts == [
        CLASSIFICATION + "Good morning, sir.",
        CLASSIFICATION + "Hello there.",
        CLASSIFICATION + "Open my calendar and",
    ]


async def test_without_a_previous_line_only_the_user_segments_are_embedded():
    embedder = ScriptedEmbedder()
    subject = reflex(0.0, {})
    subject._embedder = embedder  # type: ignore[assignment]
    await subject.opener("Hello there. Open my calendar", None, "U-1")
    assert embedder.texts == [CLASSIFICATION + "Hello there.", CLASSIFICATION + "Open my calendar"]


async def test_the_heads_read_the_feature_vector_of_the_turn():
    seen: list[int] = []

    class Recording(ScriptedHead):
        def probabilities(self, vector: np.ndarray) -> np.ndarray:
            seen.append(vector.shape[0])
            return super().probabilities(vector)

    subject = reflex(0.9, {"greeting": 0.9})
    subject._gate = Recording(GATE_LABELS, {"speak": 0.9, "silence": 0.1})  # type: ignore[assignment]
    await subject.opener("Good morning.", "Hello.", "U-1")
    assert seen == [DIMENSIONS]


def test_a_gate_with_other_labels_is_refused():
    with pytest.raises(ValueError, match="gate"):
        Reflex(
            ScriptedEmbedder(),  # type: ignore[arg-type]
            ScriptedHead(["speak", "silence", "x"], {}),  # type: ignore[arg-type]
            ScriptedHead(LABELS, {}),  # type: ignore[arg-type]
            ReflexInput("Jarvis", []),
            ReflexFeatures(),
            ReflexPhrases(PRESET, LONG_WORDS),
            lambda: datetime(2026, 12, 6, 8),
            0.6,
            0.4,
            random.Random(3),
        )


def test_a_head_class_without_a_preset_entry_is_refused():
    with pytest.raises(ValueError, match="nonsense"):
        Reflex(
            ScriptedEmbedder(),  # type: ignore[arg-type]
            ScriptedHead(GATE_LABELS, {}),  # type: ignore[arg-type]
            ScriptedHead(["nonsense"], {}),  # type: ignore[arg-type]
            ReflexInput("Jarvis", []),
            ReflexFeatures(),
            ReflexPhrases(PRESET, LONG_WORDS),
            lambda: datetime(2026, 12, 6, 8),
            0.6,
            0.4,
            random.Random(3),
        )


def test_texts_lists_every_phrase_and_fallback_once_with_sir_and_no_placeholder():
    texts = reflex(0.9, {}).texts()
    assert "Good night, sir." in texts
    assert "On it, sir." in texts
    assert {"Very well, sir.", "One moment, sir.", "Mm, I see, sir."} <= set(texts)
    assert len(texts) == len(set(texts))
    assert not any("{owner}" in text for text in texts)


async def test_each_call_logs_the_utterance_id_the_judged_text_and_the_previous_line():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="DEBUG")
    try:
        await reflex(0.9, {"greeting": 0.9}).opener("Good morning, Jarvis.", "Hello, sir.", "U-7")
    finally:
        logger.remove(sink)
    [line] = [line for line in lines if line.startswith("Reflex:")]
    assert "utt=U-7" in line
    assert "text='Good morning, Jarvis.'" in line
    assert "prev='Hello, sir.'" in line
    assert "class=greeting" in line
