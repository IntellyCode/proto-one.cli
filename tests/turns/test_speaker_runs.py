import threading

from jarvis.contracts import Correction, FinalTranscript, HeardRun, PartialTranscript, Person
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.owner import owner
from tests.turns.fakes import FakePeople, label, tokens, words

END = 100.0
DENIS = Person(
    person_id="owner", name="Denis", guest_number=None, created_ts=1.0, last_spoken_ts=None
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
    people = FakePeople([DENIS, GUEST])
    people.by_utterance["U-1"] = list(labels)
    return SpeakerRuns(people, owner()), people


def test_an_unlabelled_turn_is_the_owner_by_the_current_label():
    named = owner(None)
    speakers = SpeakerRuns(FakePeople(), named)
    assert speakers.owner_heard("Hello.", 1.0).runs[0].display == "the owner"
    named.name = "Denis"
    assert speakers.owner_heard("Hello.", 1.0).runs[0].display == "Denis"


def test_words_join_the_label_holding_their_midpoint_and_form_one_run_per_speaker():
    speakers, _ = runs(
        label("Denis", 98.0, 99.2),
        label("Guest 1", 99.2, 99.8, person_id=None, band="unknown"),
        label("Denis", 99.8, 100.0, band="tentative"),
    )
    heard = speakers.heard(final("so the urns no the lottery right"))
    assert [(run.display, run.band, run.text) for run in heard.runs] == [
        ("Denis", "known", "so the urns"),
        ("Guest 1", "unknown", "no the lottery"),
        ("Denis", "tentative", "right"),
    ]
    guest = heard.runs[1]
    assert (guest.person_id, guest.start_ts, guest.end_ts) == ("PN-1", 99.2, 99.8)


def test_a_word_outside_every_span_joins_the_nearest_label():
    speakers, _ = runs(label("Denis", 98.0, 98.5), label("Guest 1", 99.6, 100.0, person_id=None))
    heard = speakers.heard(final("one two three four five six seven eight nine ten"))
    assert [run.text for run in heard.runs] == [
        "one two three four five",
        "six seven eight nine ten",
    ]


def test_one_speaker_keeps_the_transcript_whole_with_the_weakest_band():
    speakers, _ = runs(label("Denis", 98.0, 99.0), label("Denis", 99.0, 100.0, band="tentative"))
    heard = speakers.heard(final("night uncertainty", "Knightian uncertainty"))
    assert heard.runs == [
        HeardRun(
            person_id="owner",
            display="Denis",
            band="tentative",
            text="Knightian uncertainty",
            start_ts=END - 2,
            end_ts=END,
        )
    ]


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
    speakers, _ = runs(label("Denis", 99.0, 99.6), label("Varga", 99.6, 100.0, person_id="PN-L"))
    heard = speakers.heard(
        final("so what night uncertainty", "so what Knightian uncertainty", [correction])
    )
    assert [run.text for run in heard.runs] == ["so what", "Knightian uncertainty"]


def test_an_utterance_without_labels_is_the_assumed_owner():
    speakers, _ = runs()
    (run,) = speakers.heard(final("hello there")).runs
    assert (run.person_id, run.display, run.band, run.text) == (
        "owner",
        "Denis",
        "assumed",
        "hello there",
    )


def test_of_returns_the_latest_heard_of_its_utterance_and_present_lists_the_roster():
    speakers, _ = runs(label("Denis", 98.0, 100.0))
    heard = speakers.heard(final("hello"))
    assert speakers.of("U-1") is heard
    assert speakers.of("U-2") is None
    assert speakers.present() == ["Denis", "Guest 1"]


def test_bands_name_each_speaker_of_the_latest_turn():
    speakers, _ = runs(
        label("Denis", 98.0, 99.2),
        label("Guest 1", 99.2, 99.8, person_id=None, band="unknown"),
        label("Denis", 99.8, 100.0, band="tentative"),
    )
    speakers.heard(final("so the urns no the lottery right"))
    assert speakers.bands() == {"owner": "known", "PN-1": "unknown"}


def test_bands_are_empty_before_a_turn():
    speakers, _ = runs()
    assert speakers.bands() == {}


def test_partial_splits_the_words_so_far_by_speaker_and_keeps_no_latest():
    speakers, _ = runs(
        label("Denis", 98.0, 99.4), label("Guest 1", 99.4, 100.0, person_id=None, band="unknown")
    )
    text = "so the urns no the lottery"
    heard = speakers.partial(
        PartialTranscript(ts=END, utterance_id="U-1", text=text, words=words(text, END))
    )
    assert [(run.person_id, run.display, run.text) for run in heard.runs] == [
        ("owner", "Denis", "so the urns"),
        ("PN-1", "Guest 1", "no the lottery"),
    ]
    assert speakers.of("U-1") is None


def test_a_correction_that_ends_before_its_first_word_still_advances():
    speakers, _ = runs(
        label("Denis", 98.0, 99.5),
        label("Guest 1", 99.5, 100.0, person_id=None, band="unknown"),
    )
    written = words("a b c", END)
    correction = Correction(
        raw_span="a",
        term="x",
        term_id="L-1",
        alias_id=None,
        method="fuzzy",
        cost=0.2,
        start_ts=written[0].start_ts,
        end_ts=written[0].end_ts - 0.2,
        start=0,
        end=1,
    )
    partial = PartialTranscript(
        ts=END,
        utterance_id="U-1",
        text="x b c",
        words=written,
        corrections=[correction],
    )
    heard: list = []
    thread = threading.Thread(target=lambda: heard.append(speakers.partial(partial)), daemon=True)
    thread.start()
    thread.join(2)
    assert not thread.is_alive()
    (result,) = heard
    assert " ".join(run.text for run in result.runs).split() == ["x", "b", "c"]


def test_a_partial_of_one_speaker_spans_its_words_and_owner_heard_is_the_owner():
    speakers, _ = runs(label("Denis", 98.0, 100.0))
    heard = speakers.partial(
        PartialTranscript(ts=END, utterance_id="U-1", text="hello", words=words("hello", END))
    )
    (run,) = heard.runs
    assert (run.text, run.start_ts, run.end_ts) == ("hello", END - 0.2, END)
    (typed,) = speakers.owner_heard("typed line", 5.0).runs
    assert (typed.person_id, typed.display, typed.band, typed.text) == (
        "owner",
        "Denis",
        "assumed",
        "typed line",
    )
