import pytest

from jarvis.audio.sentence_fixer import SentenceFixer
from jarvis.contracts import FinalTranscript, Token, Word


def words(*spans: tuple[str, float, float]) -> list[Word]:
    return [Word(text=text, start_ts=start, end_ts=end) for text, start, end in spans]


def sentence(text: str, t_start: float, t_end: float, confidence: float = 1.0) -> FinalTranscript:
    return FinalTranscript(
        ts=t_end,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=words((text, t_start, t_end)),
        tokens=[Token(text=text, start_ts=t_start, end_ts=t_end, confidence=confidence)],
        corrections=[],
        t_start=t_start,
        t_end=t_end,
        mean_confidence=confidence,
    )


def test_a_cut_lands_in_the_gap_after_the_latest_mark_a_word_follows():
    fixer = SentenceFixer()
    live = words(
        ("One.", 0.0, 0.4), ("Two", 0.6, 0.8), ("three?", 0.8, 1.2), ("Four", 1.5, 1.7)
    )
    assert fixer.cut(live) == pytest.approx(1.35)


@pytest.mark.parametrize(
    "live",
    [
        words(("One", 0.0, 0.4), ("two.", 0.5, 0.9)),
        words(("One,", 0.0, 0.4), ("two", 0.5, 0.9)),
        words(("One.", 0.0, 0.4), ("two", 0.46, 0.9)),
        [],
    ],
)
def test_no_cut_without_a_mark_and_a_gap_before_the_next_word(live: list[Word]):
    assert SentenceFixer().cut(live) is None


def test_a_cut_lies_after_the_latest_fixed_sentence():
    fixer = SentenceFixer()
    fixer.fix(sentence("One.", 0.0, 1.0))
    assert fixer.end_ts == 1.0
    assert fixer.cut(words(("Two.", 0.2, 0.6), ("Three", 0.8, 1.0))) is None
    assert fixer.cut(words(("Two.", 1.1, 1.5), ("Three", 1.7, 1.9))) == pytest.approx(1.6)


def test_running_joins_the_fixed_sentences_with_the_live_words():
    fixer = SentenceFixer()
    fixer.fix(sentence("One.", 0.0, 1.0))
    live = words(("Two", 1.2, 1.5))
    token = Token(text=" Two", start_ts=1.2, end_ts=1.5, confidence=0.9)
    text, running_words, running_tokens = fixer.running("Two", live, [token])
    assert text == "One. Two"
    assert [word.text for word in running_words] == ["One.", "Two"]
    assert [t.text for t in running_tokens] == ["One.", " Two"]
    assert fixer.running("", [], [])[0] == "One."


def test_join_composes_consecutive_passes_into_one_transcript():
    parts = [sentence("One.", 0.0, 1.0, 0.8), sentence("", 1.0, 1.2), sentence("Two", 1.2, 2.0)]
    parts[1] = parts[1].model_copy(update={"words": [], "tokens": []})
    joined = SentenceFixer.join(parts)
    assert (joined.text, joined.raw_text) == ("One. Two", "One. Two")
    assert [word.text for word in joined.words] == ["One.", "Two"]
    assert (joined.t_start, joined.t_end) == (0.0, 2.0)
    assert joined.mean_confidence == pytest.approx(0.9)
    assert joined.corrections == []


def test_clear_drops_the_fixed_sentences():
    fixer = SentenceFixer()
    fixer.fix(sentence("One.", 0.0, 1.0))
    fixer.clear()
    assert (fixer.sentences, fixer.end_ts) == ([], None)
