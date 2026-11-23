import math

from jarvis.contracts import Correction, FinalTranscript
from jarvis.turns.final_slice import aligned_end, final_since, normalised, time_at
from tests.turns.fakes import tokens, words

END = 10.0
TEXT = "remind me to call Sam and then tell Kim"


def final(corrections=(), text: str = TEXT) -> FinalTranscript:
    return FinalTranscript(
        ts=END,
        utterance_id="U-1",
        text=text,
        raw_text=TEXT,
        words=words(TEXT, END),
        tokens=tokens(TEXT, END),
        corrections=list(corrections),
        t_start=END - 3,
        t_end=END,
        mean_confidence=0.9,
    )


def test_the_slice_keeps_the_words_whose_midpoint_lies_at_or_after_the_time():
    whole = final()
    boundary = whole.words[4].end_ts
    later = final_since(whole, boundary)
    assert later.text == "and then tell Kim"
    assert later.raw_text == "and then tell Kim"
    assert [word.text for word in later.words] == ["and", "then", "tell", "Kim"]
    assert [token.text.strip() for token in later.tokens] == ["and", "then", "tell", "Kim"]
    assert later.t_start == whole.words[5].start_ts
    assert (later.utterance_id, later.t_end) == ("U-1", END)


def test_a_slice_from_before_the_first_word_is_the_whole_transcript():
    whole = final()
    assert final_since(whole, float("-inf")) is whole


def test_a_slice_past_the_last_word_is_empty():
    empty = final_since(final(), END + 1.0)
    assert (empty.text, empty.raw_text, empty.words, empty.tokens, empty.corrections) == (
        "",
        "",
        [],
        [],
        [],
    )


def test_a_correction_inside_the_slice_moves_with_its_text():
    whole = final()
    sam = whole.words[4]
    correction = Correction(
        raw_span="Sam",
        term="Samuel",
        term_id="L-1",
        alias_id=None,
        method="fuzzy",
        cost=0.1,
        start_ts=sam.start_ts,
        end_ts=sam.end_ts,
        start=TEXT.index("Sam"),
        end=TEXT.index("Sam") + 6,
    )
    corrected = final([correction], TEXT.replace("Sam", "Samuel"))
    later = final_since(corrected, whole.words[2].end_ts)
    assert later.text == "call Samuel and then tell Kim"
    (moved,) = later.corrections
    assert later.text[moved.start : moved.end] == "Samuel"
    assert final_since(corrected, whole.words[4].end_ts).corrections == []


def test_words_align_by_text_when_the_recogniser_moved_and_respelled_them():
    earlier = ["what", "did", "jilbo", "write"]
    later = ["what", "did", "gilboa", "write", "about", "it"]
    assert aligned_end(earlier, later) == 4
    assert aligned_end([], later) == 0


def test_the_split_time_keeps_the_word_at_the_index_first():
    whole = final()
    assert time_at(whole, 0) == -math.inf
    assert time_at(whole, len(whole.words)) == math.inf
    later = final_since(whole, time_at(whole, 5))
    assert later.text == "and then tell Kim"
    assert normalised(whole)[:2] == ["remind", "me"]
