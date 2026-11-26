from jarvis.contracts import FinalTranscript, Heard
from jarvis.turns.speaker_runs import KEPT_UTTERANCES, SpeakerRuns
from tests.fakes.owner import owner
from tests.turns.fakes import heard, tokens, words

END = 100.0


def final(text: str, utterance_id: str = "U-1") -> FinalTranscript:
    return FinalTranscript(
        ts=END,
        utterance_id=utterance_id,
        text=text,
        raw_text=text,
        words=words(text, END),
        tokens=tokens(text, END),
        corrections=[],
        t_start=END - 2,
        t_end=END,
        mean_confidence=0.9,
    )


def test_a_turn_is_one_run_of_the_owner_by_the_current_label():
    named = owner(None)
    speakers = SpeakerRuns(named)
    assert speakers.owner_heard("Hello.", 1.0).runs[0].display == "the owner"
    named.name = "Alex"
    run = speakers.heard(final("so the lottery right")).runs[0]
    assert (run.person_id, run.display, run.band, run.text) == (
        "owner",
        "Alex",
        "assumed",
        "so the lottery right",
    )
    assert (run.start_ts, run.end_ts) == (END - 2, END)


def test_heard_keeps_the_utterance_for_of():
    speakers = SpeakerRuns(owner())
    kept = speakers.heard(final("hello there"))
    assert speakers.of("U-1") == kept
    assert speakers.of("U-2") is None
    assert speakers.of(None) is None


def test_owner_heard_marks_typed_text():
    typed = SpeakerRuns(owner()).owner_heard("Hello.", 1.0, typed=True)
    assert typed.typed is True
    assert typed.runs[0].typed is True


def test_a_piece_holds_the_later_words_and_keeps_nothing():
    speakers = SpeakerRuns(owner())
    whole = final("one two three four five six seven eight nine ten")
    piece = speakers.piece(whole, whole.words[4].end_ts)
    assert [(run.display, run.text) for run in piece.runs] == [
        ("Alex", "six seven eight nine ten")
    ]
    assert speakers.of("U-1") is None


def test_join_keeps_the_runs_in_order_for_with_held():
    speakers = SpeakerRuns(owner())
    speakers.heard(final("first", "U-1"))
    joined = speakers.join("U-2", [heard("one"), heard("two")])
    assert [run.text for run in joined.runs] == ["one", "two"]
    assert speakers.with_held("U-2") == joined
    assert speakers.with_held("U-1") == speakers.of("U-1")
    assert speakers.with_held(None) is None


def test_seed_keeps_a_heard_and_the_oldest_utterance_leaves_past_the_cap():
    speakers = SpeakerRuns(owner())
    for index in range(KEPT_UTTERANCES + 1):
        speakers.seed(f"U-{index}", Heard(runs=[]))
    assert speakers.of("U-0") is None
    assert speakers.of(f"U-{KEPT_UTTERANCES}") == Heard(runs=[])
