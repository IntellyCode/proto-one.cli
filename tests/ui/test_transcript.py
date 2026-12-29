import pytest

from jarvis.contracts import (
    ClauseStarted,
    ListeningChanged,
    PartialTranscript,
    PlaybackChanged,
    ToolAnswered,
    ToolCalled,
    TranscriptionChanged,
    TurnProvisional,
    TurnReceived,
    TurnRecorded,
    TurnWithdrawn,
    UserTextSubmitted,
    Word,
)
from jarvis.ui.transcript import Transcript
from tests.contracts.samples import TS, TURN_RECORD

CPS = 1000.0


def heard(uid: str, text: str) -> TurnProvisional:
    return TurnProvisional(ts=TS, utterance_id=uid, text=text, end_ts=1.0)


def partial(uid: str, text: str) -> PartialTranscript:
    return PartialTranscript(ts=TS, utterance_id=uid, text=text, words=[])


def record(speaker: str, text: str, uid: str | None, channel: str = "voice", t: float = 1.0):
    update = {"speaker": speaker, "text": text, "utterance_id": uid, "channel": channel}
    update |= {"turn_id": f"T-{uid}", "t_start": t, "t_end": t, "corrections": []}
    return TurnRecorded(ts=TS, record=TURN_RECORD.model_copy(update=update))


def clause(reply: str, text: str, seconds: float | None = 0.0) -> ClauseStarted:
    return ClauseStarted(
        ts=TS, utterance_id=reply, clause_id=f"{reply}-{text}", text=text, seconds=seconds
    )


def playback(reply: str, playing: bool) -> PlaybackChanged:
    return PlaybackChanged(ts=TS, playing=playing, utterance_id=reply, typed=False)


def called(reply: str, call: str) -> ToolCalled:
    return ToolCalled(ts=TS, reply_id=reply, call_id=call, name="note", args="{}")


def answered(reply: str, call: str) -> ToolAnswered:
    return ToolAnswered(ts=TS, reply_id=reply, call_id=call, result="saved", failed=False)


def typed(uid: str, text: str) -> UserTextSubmitted:
    return UserTextSubmitted(ts=TS, text=text, utterance_id=uid)


def shown(events: list) -> list[tuple[str, str]]:
    transcript = Transcript(chars_per_s=CPS)
    for number, event in enumerate(events):
        transcript.apply(event, float(number))
        transcript.reveal(float(number) + 0.5)
    return rows(transcript)


def rows(transcript: Transcript) -> list[tuple[str, str]]:
    return [
        ("tool", f"{e.label}|{e.name}|{e.result}") if e.kind == "tool" else (e.label, str(e.words))
        for e in transcript.entries
    ]


SPOKEN = [heard("U1", "hi"), record("user", "hi", "U1")]
TYPED = [typed("U1", "hi"), record("user", "hi", "U1", "text")]
HI = [("You", "hi")]
ASKED = [heard("U2", "and")]
TOOL = [called("R", "k"), answered("R", "k")]

REPLIES = {
    "speech then tool": (
        [clause("R", "Checking."), *TOOL, clause("R", "Done.")],
        "Checking. Done.",
        [("Jarvis", "Checking. Done."), ("tool", "|note|saved")],
    ),
    "tool then speech": (
        [*TOOL, clause("R", "Done.")],
        "Done.",
        [("tool", "Jarvis|note|saved"), ("", "Done.")],
    ),
    "tool alone": ([*TOOL], "", [("tool", "Jarvis|note|saved")]),
    "cut": (
        [clause("R", "One two three."), playback("R", False)],
        "One two…",
        [("Jarvis", "One two…")],
    ),
    "failure line": (
        [clause("R", "Half of it."), clause("R", "I lost the connection.")],
        "Half of it. I lost the connection.",
        [("Jarvis", "Half of it. I lost the connection.")],
    ),
    "two paragraphs": (
        [clause("R", "Long ago.\n\n"), playback("R", False), clause("R", "A keeper.")],
        "Long ago.\n\nA keeper.",
        [("Jarvis", "Long ago.\n\nA keeper.")],
    ),
}


@pytest.mark.parametrize("name", REPLIES)
def test_a_reply_reads_the_same_spoken_and_typed(name):
    events, text, entries = REPLIES[name]
    for start, channel in ((SPOKEN, "voice"), (TYPED, "text")):
        end = [record("assistant", text, "R", channel)]
        assert shown([*start, *events, *end]) == [*HI, *entries]


@pytest.mark.parametrize("name", REPLIES)
def test_the_record_keeps_the_rows_of_the_reply_shown_live(name):
    events, text, entries = REPLIES[name]
    live = shown([*SPOKEN, *events])
    final = shown([*SPOKEN, *events, record("assistant", text, "R")])
    assert [kind for kind, words in live if words] == [kind for kind, _ in final][: len(live)]


TABLE = {
    "news has its own entry": (
        [clause("N", "The build is done."), record("assistant", "The build is done.", "N")],
        [("Jarvis", "The build is done.")],
    ),
    "a late record leaves his next words": (
        [*SPOKEN, clause("R", "Fine."), *ASKED, record("assistant", "Fine.", "R")],
        [*HI, ("Jarvis", "Fine."), ("You", "and")],
    ),
    "a late record of his words leaves the next ones": (
        [heard("U1", "hi"), *ASKED, record("user", "hi", "U1")],
        [*HI, ("You", "and")],
    ),
    "a record sweeps the provisional words above it": (
        [heard("U0", "um"), heard("U1", "hi"), record("user", "hi", "U1")],
        HI,
    ),
    "dropped words leave": (
        [*SPOKEN, *ASKED, TurnWithdrawn(ts=TS, utterance_id="U2", dropped=True)],
        HI,
    ),
    "words he goes on from stay": (
        [*ASKED, TurnWithdrawn(ts=TS, utterance_id="U2"), partial("U2", "and then")],
        [("You", "and")],
    ),
    "transcribing removes provisional words": (
        [*ASKED, TranscriptionChanged(ts=TS, on=True, source="key"), heard("U3", "dictated")],
        [],
    ),
    "a typed record updates its line": (
        [typed("U1", "h"), typed("U2", "there"), record("user", "hi", "U1", "text")],
        [("You", "hi"), ("You", "there")],
    ),
    "tool rows stay with their reply": (
        [clause("R", "Checking."), *ASKED, *TOOL],
        [("Jarvis", "Checking."), ("tool", "|note|saved"), ("You", "and")],
    ),
    "a reply with a tool draws apart from the one above": (
        [
            clause("N", "Done."),
            record("assistant", "Done.", "N"),
            clause("R", "Checking."),
            *TOOL,
            record("assistant", "Checking.", "R", t=2.0),
        ],
        [("Jarvis", "Done."), ("Jarvis", "Checking."), ("tool", "|note|saved")],
    ),
    "received words stay provisional": (
        [*ASKED, TurnReceived(ts=TS, utterance_id="U2")],
        [("You", "and")],
    ),
}


@pytest.mark.parametrize("name", TABLE)
def test_events_become_entries(name):
    events, entries = TABLE[name]
    assert shown(events) == entries


def test_history_fills_the_entries_of_a_live_conversation():
    live = [*SPOKEN, clause("R", "Fine."), record("assistant", "Fine.", "R", t=9.0)]
    transcript = Transcript(chars_per_s=CPS)
    transcript.history([e.record for e in live if isinstance(e, TurnRecorded)])
    assert rows(transcript) == shown(live)


def test_a_record_returns_its_own_words_before_they_join():
    transcript = Transcript(chars_per_s=CPS)
    transcript.apply(record("user", "one", "U1"), 0.0)
    own = transcript.apply(record("user", "two", "U2", t=2.0), 1.0)
    assert (own.label, own.words) == ("You", "two")
    assert rows(transcript) == [("You", "one two")]


def live(transcript: Transcript) -> dict[str, str]:
    return {key: words.text for key, words in transcript.live.items()}


def timed(uid: str, text: str, *pieces: tuple[str, float]) -> PartialTranscript:
    words = [Word(text=word, start_ts=start, end_ts=start + 0.3) for word, start in pieces]
    return partial(uid, text).model_copy(update={"words": words})


def fed(*events) -> Transcript:
    transcript = Transcript()
    for number, event in enumerate(events):
        transcript.apply(event, float(number))
    return transcript


def test_live_words_show_until_the_record_closes_them():
    transcript = fed(partial("U1", "so what"))
    assert live(transcript) == {"U1": "so what"}
    for event in (record("user", "so what", "U1"), partial("U1", "so what now")):
        transcript.apply(event, 1.0)
    assert not transcript.live


def test_a_provisional_turn_holds_its_words_and_the_live_line_shows_the_later_ones():
    transcript = fed(partial("U1", "Do it"), heard("U1", "Do it now"))
    assert not transcript.live
    transcript.apply(TurnWithdrawn(ts=TS, utterance_id="U1"), 3.0)
    words = (("Do", 0.0), ("it", 0.3), ("now", 0.6), ("and", 1.0), ("then", 1.3))
    transcript.apply(timed("U1", "Do it now and then", *words), 4.0)
    assert live(transcript) == {"U1": "and then"}


def test_a_re_split_early_word_leaves_the_live_line_at_the_withdrawn_time():
    words = (("Do", 0.0), ("it", 0.3), ("now", 0.6), ("and", 1.0))
    transcript = fed(
        heard("U1", "Doit now"),
        TurnWithdrawn(ts=TS, utterance_id="U1"),
        timed("U1", "Do it now and", *words),
    )
    assert live(transcript) == {"U1": "and"}


def test_transcription_keeps_its_speech_off_the_screen_and_clears_it_at_each_change():
    on = TranscriptionChanged(ts=TS, on=True, source="key")
    off = TranscriptionChanged(ts=TS, on=False, source="key")
    transcript = fed(partial("U1", "earlier words"), on)
    assert not transcript.live
    for event in (partial("U2", "dictated"), off, partial("U2", "dictated words")):
        transcript.apply(event, 2.0)
    transcript.apply(heard("U2", "dictated words"), 3.0)
    assert not transcript.live and not transcript.entries
    transcript.apply(partial("U3", "to Jarvis"), 4.0)
    assert live(transcript) == {"U3": "to Jarvis"}


def test_closing_the_gate_clears_the_live_words():
    muted = ListeningChanged(ts=TS, muted=True, reason="said_for_else")
    assert not fed(partial("U1", "what is"), muted).live


def test_a_record_without_words_draws_nothing_after_a_reload():
    transcript = Transcript()
    transcript.history(
        [record("user", "hi", "U1").record, record("assistant", "", "R", t=2.0).record]
    )
    assert rows(transcript) == HI


def test_a_reply_whose_voice_fails_keeps_the_words_heard():
    events = [*SPOKEN, clause("R", "Half of it."), *TOOL, playback("R", False)]
    assert shown([*events, record("assistant", "", "R")]) == [
        *HI,
        ("Jarvis", "Half of it."),
        ("tool", "|note|saved"),
    ]


def test_a_dropped_utterance_leaves_the_live_words():
    withdrawn = TurnWithdrawn(ts=TS, utterance_id="U1", dropped=True)
    transcript = fed(partial("U1", "yeah"), withdrawn, partial("U1", "yeah"))
    assert not transcript.live and not transcript.entries


def test_a_line_typed_while_he_speaks_stands_below_his_sentence():
    events = [
        partial("U1", "remember"),
        typed("U2", "room twelve"),
        heard("U1", "remember the meeting"),
        record("user", "remember the meeting", "U1"),
    ]
    assert shown(events) == [("You", "remember the meeting"), ("You", "room twelve")]
