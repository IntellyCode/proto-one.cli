from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.turns.barge_in_detector import BargeInDetector, words

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").audio
CLAUSE = "The meeting starts at noon."


def feed(detector: BargeInDetector, probs: list[float], words: list[str]) -> list[bool]:
    return [detector.update(p, i * 0.032, words, CLAUSE) for i, p in enumerate(probs)]


def test_the_shared_tokenizer_keeps_digits_and_apostrophes():
    assert words("Wait, it's 2 o'clock.") == ["wait", "it's", "2", "o'clock"]


def test_fires_after_500_ms_of_speech_with_two_new_words():
    fired = feed(BargeInDetector(CONFIG), [0.9] * 17, ["wait", "stop"])
    assert fired.index(True) == 16


def test_words_of_the_played_clause_do_not_count():
    assert not any(feed(BargeInDetector(CONFIG), [0.9] * 30, ["the", "meeting", "noon"]))


def test_one_new_word_is_not_enough():
    assert not any(feed(BargeInDetector(CONFIG), [0.9] * 30, ["the", "wait"]))


def test_a_frame_below_the_threshold_restarts_the_run():
    fired = feed(BargeInDetector(CONFIG), [0.9] * 10 + [0.5] + [0.9] * 15, ["wait", "stop"])
    assert not any(fired)


def test_reset_clears_the_run():
    detector = BargeInDetector(CONFIG)
    feed(detector, [0.9] * 10, ["wait", "stop"])
    detector.reset()
    assert not detector.update(0.9, 0.5, ["wait", "stop"], CLAUSE)
