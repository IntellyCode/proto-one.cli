import pytest
from parakeet_mlx import AlignedToken

from jarvis.audio.words import tokens_from_aligned, words_from_tokens


def token(text: str, start: float, duration: float, confidence: float = 1.0) -> AlignedToken:
    return AlignedToken(id=0, text=text, start=start, duration=duration, confidence=confidence)


def test_joins_sub_word_tokens_into_words():
    tokens = [token(" The", 0.0, 0.16), token(" qu", 0.24, 0.08), token("ick", 0.32, 0.16)]
    words = words_from_tokens(tokens, 0.0)
    assert [word.text for word in words] == ["The", "quick"]


def test_converts_times_to_wall_clock():
    tokens = [token(" qu", 0.24, 0.08), token("ick", 0.32, 0.16), token(",", 0.48, 0.08)]
    [word] = words_from_tokens(tokens, 1000.0)
    assert word.text == "quick,"
    assert word.start_ts == pytest.approx(1000.24)
    assert word.end_ts == pytest.approx(1000.48)


def test_late_sentence_punctuation_leaves_the_last_word_end():
    tokens = [
        token(" my", 1.2, 0.16),
        token(" first", 1.44, 0.24),
        token(" quest", 1.84, 0.24),
        token("ion", 2.08, 0.16),
        token(".", 3.76, 0.32),
        token(" And", 4.08, 0.16),
    ]
    words = words_from_tokens(tokens, 0.0)
    assert [word.text for word in words] == ["my", "first", "question.", "And"]
    assert words[2].end_ts == pytest.approx(2.24)
    assert words[3].start_ts == pytest.approx(4.08)


def test_first_token_without_space_starts_a_word():
    words = words_from_tokens([token("Hi", 0.0, 0.08), token(" there", 0.08, 0.16)], 5.0)
    assert [word.text for word in words] == ["Hi", "there"]
    assert words_from_tokens([], 5.0) == []


def test_tokens_keep_every_token_with_its_confidence():
    tokens = [
        token(" Jer", 0.0, 0.16, 0.87),
        token("vis", 0.16, 0.08, 0.95),
        token(",", 0.24, 0.08),
    ]
    kept = tokens_from_aligned(tokens, 1000.0)
    assert [(t.text, t.confidence) for t in kept] == [(" Jer", 0.87), ("vis", 0.95), (",", 1.0)]
    assert (kept[1].start_ts, kept[1].end_ts) == pytest.approx((1000.16, 1000.24))


def test_punctuation_after_a_word_joins_it_and_opens_no_word():
    tokens = [token(" word", 0.0, 0.1, 0.8), token("!", 0.1, 0.05, 0.9)]
    words = words_from_tokens(tokens, 0.0)
    assert [word.text for word in words] == ["word!"]
    assert words[0].end_ts == pytest.approx(0.1)


def test_a_multi_token_word_carries_the_mean_confidence_of_its_tokens():
    tokens = [token(" qu", 0.0, 0.1, 0.9), token("ick", 0.1, 0.1, 0.5)]
    [word] = words_from_tokens(tokens, 0.0)
    assert word.text == "quick"
    assert word.confidence == pytest.approx(0.7)


def test_whitespace_only_tokens_join_the_current_word():
    tokens = [token(" hi", 0.0, 0.1), token(" ", 0.1, 0.02), token(" there", 0.12, 0.1)]
    words = words_from_tokens(tokens, 0.0)
    assert [word.text for word in words] == ["hi", "there"]


def test_leading_whitespace_and_punctuation_join_the_first_word():
    tokens = [token(" ", 0.0, 0.02), token(" ,", 0.02, 0.02), token(" Hi", 0.04, 0.08)]
    words = words_from_tokens(tokens, 0.0)
    assert [word.text for word in words] == [", Hi"]
    assert words[0].start_ts == pytest.approx(0.0)


def test_a_zero_confidence_token_decides_the_word_confidence():
    tokens = [token(" the", 0.0, 0.1, 0.9), token("re", 0.1, 0.1, 0.0)]
    [word] = words_from_tokens(tokens, 0.0)
    assert word.text == "there"
    assert word.confidence == pytest.approx(0.45)
