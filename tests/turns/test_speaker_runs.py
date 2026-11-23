from jarvis.contracts import (
    Correction,
    FinalTranscript,
    HeardRun,
    PartialTranscript,
    Person,
    Word,
)
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.owner import owner
from tests.turns.fakes import FakePeople, label, tokens, words

END = 100.0
ALEX = Person(
    person_id="owner", name="Alex", guest_number=None, created_ts=1.0, last_spoken_ts=None
)
GUEST = Person(person_id="PN-1", name=None, guest_number=1, created_ts=2.0, last_spoken_ts=None)


def final(text: str, corrected: str | None = None, corrections=()) -> FinalTranscript:
    return FinalTranscript(
        ts=END,
        utterance_id="U-1",
        text=corrected or text,
        raw_text=text,
        words=words(text, END),
        tokens=tokens(text, END),
        corrections=list(corrections),
        t_start=END - 2,
        t_end=END,
        mean_confidence=0.9,
    )


def runs(*labels) -> tuple[SpeakerRuns, FakePeople]:
    people = FakePeople([ALEX, GUEST])
    people.by_utterance["U-1"] = list(labels)
    return SpeakerRuns(people, owner()), people


def test_an_unlabelled_turn_is_the_owner_by_the_current_label():
    named = owner(None)
    speakers = SpeakerRuns(FakePeople(), named)
    assert speakers.owner_heard("Hello.", 1.0).runs[0].display == "the owner"
    named.name = "Alex"
    assert speakers.owner_heard("Hello.", 1.0).runs[0].display == "Alex"


def test_words_join_the_label_holding_their_midpoint_and_form_one_run_per_speaker():
    speakers, _ = runs(
        label("Alex", 98.0, 99.2),
        label("Guest 1", 99.2, 99.8, person_id=None, band="unknown"),
        label("Alex", 99.8, 100.0, band="tentative"),
    )
    heard = speakers.heard(final("so the urns no the lottery right"))
    assert [(run.display, run.band, run.text) for run in heard.runs] == [
        ("Alex", "known", "so the urns"),
        ("Guest 1", "unknown", "no the lottery"),
        ("Alex", "tentative", "right"),
    ]
    guest = heard.runs[1]
    assert (guest.person_id, guest.start_ts, guest.end_ts) == ("PN-1", 99.2, 99.8)


def test_one_speaker_keeps_the_transcript_whole_with_the_weakest_band():
    speakers, _ = runs(label("Alex", 98.0, 99.0), label("Alex", 99.0, 100.0, band="tentative"))
    heard = speakers.heard(final("night uncertainty", "Knightian uncertainty"))
    assert heard.runs == [
        HeardRun(
            person_id="owner",
            display="Alex",
            band="tentative",
            text="Knightian uncertainty",
            start_ts=END - 2,
            end_ts=END,
            speech_s=1.0,
        )
    ]


def test_a_run_measures_the_speech_of_its_labels():
    speakers, _ = runs(
        label("Guest 1", 99.3, 99.64, person_id=None, band="unknown"),
        label("Alex", 99.7, 100.0),
    )
    heard = speakers.heard(final("hey jarvis so uh um well figure out the window"))
    guest, alex = heard.runs
    assert guest.end_ts - guest.start_ts > 1.5
    assert round(guest.speech_s, 2) == 0.34
    assert round(alex.speech_s, 2) == 0.3


def test_a_run_of_several_carries_its_corrected_words():
    correction = Correction(
        raw_span="night",
        term="Knightian",
        term_id="L-1",
        alias_id=None,
        method="fuzzy",
        cost=0.2,
        start_ts=99.6,
        end_ts=99.8,
        start=8,
        end=17,
    )
    speakers, _ = runs(label("Alex", 99.0, 99.6), label("Varga", 99.6, 100.0, person_id="PN-L"))
    heard = speakers.heard(
        final("so what night uncertainty", "so what Knightian uncertainty", [correction])
    )
    assert [run.text for run in heard.runs] == ["so what", "Knightian uncertainty"]


def test_an_utterance_without_labels_is_the_assumed_owner():
    speakers, _ = runs()
    (run,) = speakers.heard(final("hello there")).runs
    assert (run.person_id, run.display, run.band, run.text) == (
        "owner",
        "Alex",
        "assumed",
        "hello there",
    )


def test_of_returns_the_heard_of_an_earlier_utterance_and_present_lists_the_roster():
    speakers, _ = runs(label("Alex", 98.0, 100.0))
    heard = speakers.heard(final("hello"))
    speakers.heard(final("again").model_copy(update={"utterance_id": "U-2"}))
    assert speakers.of("U-1") is heard
    assert speakers.of("U-3") is None
    assert speakers.present() == ["Alex", "Guest 1"]


def test_bands_name_each_speaker_of_the_latest_turn():
    speakers, _ = runs(
        label("Alex", 98.0, 99.2),
        label("Guest 1", 99.2, 99.8, person_id=None, band="unknown"),
        label("Alex", 99.8, 100.0, band="tentative"),
    )
    speakers.heard(final("so the urns no the lottery right"))
    assert speakers.bands() == {"owner": "known", "PN-1": "unknown"}


def test_partial_splits_the_words_so_far_by_speaker_and_keeps_no_latest():
    speakers, _ = runs(
        label("Alex", 98.0, 99.4), label("Guest 1", 99.4, 100.0, person_id=None, band="unknown")
    )
    text = "so the urns no the lottery"
    heard = speakers.partial(
        PartialTranscript(ts=END, utterance_id="U-1", text=text, words=words(text, END))
    )
    assert [(run.person_id, run.display, run.text) for run in heard.runs] == [
        ("owner", "Alex", "so the urns"),
        ("PN-1", "Guest 1", "no the lottery"),
    ]
    assert speakers.of("U-1") is None


def test_a_partial_of_one_speaker_spans_its_words_and_owner_heard_is_the_owner():
    speakers, _ = runs(label("Alex", 98.0, 100.0))
    heard = speakers.partial(
        PartialTranscript(ts=END, utterance_id="U-1", text="hello", words=words("hello", END))
    )
    (run,) = heard.runs
    assert (run.text, run.start_ts, run.end_ts) == ("hello", END - 0.2, END)
    (typed,) = speakers.owner_heard("typed line", 5.0).runs
    assert (typed.person_id, typed.display, typed.band, typed.text) == (
        "owner",
        "Alex",
        "assumed",
        "typed line",
    )


def sentences(*spans: tuple[str, float, float]) -> FinalTranscript:
    text = " ".join(word for word, _, _ in spans)
    return FinalTranscript(
        ts=END,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=[Word(text=word, start_ts=start, end_ts=stop) for word, start, stop in spans],
        tokens=[],
        corrections=[],
        t_start=spans[0][1],
        t_end=spans[-1][2],
        mean_confidence=None,
    )


def test_a_complete_sentence_no_label_holds_is_an_unknown_run_beside_its_neighbour():
    speakers, _ = runs(label("Alex", 0.0, 3.0))
    heard = speakers.heard(
        sentences(
            ("Read", 0.0, 1.0), ("it", 1.0, 2.0), ("back.", 2.0, 3.0),
            ("Delete", 3.5, 4.2), ("it.", 4.2, 4.8),
        )
    )
    assert [(run.person_id, run.display, run.band, run.text) for run in heard.runs] == [
        ("owner", "Alex", "known", "Read it back."),
        (None, "Unknown", "unknown", "Delete it."),
    ]


def test_a_short_sentence_no_label_holds_joins_the_following_run():
    speakers, _ = runs(label("Alex", 1.0, 4.0))
    heard = speakers.heard(
        sentences(
            ("Jarvis.", 0.0, 0.4),
            ("Read", 1.0, 2.0), ("it", 2.0, 3.0), ("back.", 3.0, 4.0),
        )
    )
    assert [(run.person_id, run.display, run.text) for run in heard.runs] == [
        ("owner", "Alex", "Jarvis. Read it back.")
    ]


def test_a_short_last_sentence_no_label_holds_joins_the_previous_run():
    speakers, _ = runs(label("Alex", 0.0, 3.0))
    heard = speakers.heard(
        sentences(
            ("Read", 0.0, 1.0), ("it", 1.0, 2.0), ("back.", 2.0, 3.0),
            ("Thanks.", 3.5, 3.9),
        )
    )
    assert [(run.person_id, run.display, run.text) for run in heard.runs] == [
        ("owner", "Alex", "Read it back. Thanks.")
    ]


def test_a_short_sentence_standing_alone_stays_unknown():
    speakers, _ = runs(label("Alex", 5.0, 6.0))
    heard = speakers.heard(sentences(("Yes.", 0.0, 0.4)))
    assert [(run.person_id, run.display, run.band) for run in heard.runs] == [
        (None, "Unknown", "unknown")
    ]


def test_an_unfinished_tail_no_label_holds_joins_the_nearest_run():
    speakers, _ = runs(label("Alex", 0.0, 3.0))
    heard = speakers.heard(
        sentences(("Read", 0.0, 1.0), ("it", 1.0, 2.0), ("back.", 2.0, 3.0), ("Uh", 3.5, 3.8))
    )
    assert [(run.person_id, run.band, run.text) for run in heard.runs] == [
        ("owner", "known", "Read it back. Uh")
    ]


def test_a_transcript_of_short_sentences_alone_stays_unknown():
    speakers, _ = runs(label("Alex", 5.0, 6.0))
    heard = speakers.heard(sentences(("Yes.", 0.0, 0.3), ("Do", 0.5, 0.7), ("it.", 0.7, 0.9)))
    assert [(run.person_id, run.display) for run in heard.runs] == [(None, "Unknown")]


def test_a_short_sentence_between_two_matched_sentences_joins_the_following_one():
    speakers, _ = runs(label("Alex", 0.0, 2.0), label("Sam", 3.0, 5.0))
    heard = speakers.heard(
        sentences(
            ("Read", 0.0, 1.0), ("it.", 1.0, 2.0),
            ("Okay.", 2.2, 2.6),
            ("Send", 3.0, 4.0), ("it.", 4.0, 5.0),
        )
    )
    assert [(run.display, run.text) for run in heard.runs] == [
        ("Alex", "Read it."), ("Sam", "Okay. Send it.")
    ]


def test_two_short_sentences_before_a_matched_one_both_join_it():
    speakers, _ = runs(label("Alex", 1.5, 4.0))
    heard = speakers.heard(
        sentences(
            ("Jarvis.", 0.0, 0.4), ("Wait.", 0.6, 1.0),
            ("Read", 1.5, 3.0), ("it.", 3.0, 4.0),
        )
    )
    assert [(run.display, run.text) for run in heard.runs] == [
        ("Alex", "Jarvis. Wait. Read it.")
    ]



def test_a_piece_holds_the_runs_of_the_later_words_and_keeps_nothing():
    speakers, _ = runs(
        label("Alex", END - 2.0, END - 1.0),
        label("Guest 1", END - 1.0, END, person_id="PN-1"),
    )
    whole = final("one two three four five six seven eight nine ten")
    boundary = whole.words[4].end_ts
    piece = speakers.piece(whole, boundary)
    assert [(run.display, run.text) for run in piece.runs] == [
        ("Guest 1", "six seven eight nine ten")
    ]
    assert speakers.of("U-1") is None
