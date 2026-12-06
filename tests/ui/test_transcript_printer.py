from jarvis.contracts import TurnRecorded
from jarvis.ui.transcript_printer import TranscriptPrinter
from tests.contracts.samples import CORRECTION, TS, TURN_RECORD

PRINTER = TranscriptPrinter()
JARVIS = CORRECTION.model_copy(
    update={"raw_span": "Jervis", "term": "Jarvis", "start": 4, "end": 10}
)


def test_voice_turns_print_with_their_speaker():
    user = TURN_RECORD.model_copy(update={"speaker": "user", "text": "What is ambiguity?"})
    assert PRINTER.format(TurnRecorded(ts=TS, record=user)) == "You: What is ambiguity?"
    assistant = TurnRecorded(ts=TS, record=TURN_RECORD)
    assert PRINTER.format(assistant) == "Jarvis: Here is the answer."


def test_the_partial_wraps_over_the_latest_three_rows():
    text = "one two three four five six seven eight nine"
    rows = PRINTER.partial_rows([("", text[:20]), ("class:corrected", text[20:])], 12)
    plain = ["".join(piece for _, piece in row) for row in rows]
    assert plain == ["three four", "five six", "seven eight", "nine"][-3:]
    assert all(len(row) <= 12 for row in plain)
    assert ("class:corrected", "nine") in rows[-1]


def test_segments_mark_each_corrected_span():
    assert PRINTER.segments("Ask Jarvis.", [JARVIS]) == [
        ("", "Ask "),
        ("class:corrected", "Jarvis"),
        ("", "."),
    ]


RATE = 4.0


def test_the_reply_reveals_each_clause_across_its_seconds():
    reply = [("one two three four", 10.0, 2.0)]
    assert PRINTER.revealed(reply, 10.0, RATE) == ""
    assert PRINTER.revealed(reply, 11.0, RATE) == "one two"
    assert PRINTER.revealed(reply, 12.0, RATE) == "one two three four"
    reply += [("seven eight", 12.5, 1.0)]
    assert PRINTER.revealed(reply, 13.0, RATE) == "one two three four seven"


def test_a_clause_of_unknown_seconds_reveals_word_by_word_at_the_speaking_rate():
    reply = [("one two three four", 10.0, None)]
    assert PRINTER.revealed(reply, 10.0, 9.0) == ""
    assert PRINTER.revealed(reply, 11.0, 9.0) == "one two"
    assert PRINTER.revealed(reply, 12.0, 9.0) == "one two three four"


def test_a_paragraph_break_ending_a_clause_shows_with_its_last_word():
    reply = [("one two.\n\n", 10.0, 1.0), ("three", 11.0, 1.0)]
    assert PRINTER.revealed(reply[:1], 10.5, RATE) == "one"
    assert PRINTER.revealed(reply, 11.0, RATE) == "one two."
    assert PRINTER.revealed(reply, 11.5, RATE) == "one two.\n\nthree"
    assert PRINTER.revealed(reply, 12.0, RATE) == "one two.\n\nthree"


def test_the_live_partial_drops_the_sentence_mark_at_its_end():
    assert PRINTER.live_segments("so today.", []) == [("", "so today")]
    assert PRINTER.live_segments("Is it?", []) == [("", "Is it")]
    assert PRINTER.live_segments("today. And", []) == [("", "today. And")]


def test_the_live_partial_clips_a_correction_to_the_shown_text():
    correction = JARVIS.model_copy(update={"start": 4, "end": 11})
    assert PRINTER.live_segments("hi, Jarvis.", [correction]) == [
        ("", "hi, "),
        ("class:corrected", "Jarvis"),
    ]


def test_a_voice_final_keeps_its_marks():
    user = TURN_RECORD.model_copy(update={"speaker": "user", "text": "Today."})
    assert PRINTER.format(TurnRecorded(ts=TS, record=user)) == "You: Today."




def test_the_owner_label_is_the_printers_argument():
    assert TranscriptPrinter("You").live_label(None) == "You"


def test_every_reveal_prefix_of_a_reply_is_a_prefix_of_its_recorded_layout():
    recorded = "one two.\n\nthree four.\n\nfive"
    reply = [("one two.\n\n", 0.0, 1.0), ("three four.\n\n", 1.0, 1.0), ("five", 2.0, 1.0)]
    for now in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0):
        started = [clause for clause in reply if clause[1] <= now]
        assert recorded.startswith(PRINTER.revealed(started, now, RATE))
    assert PRINTER.revealed(reply[:2], 1.5, RATE) == "one two.\n\nthree"
    assert PRINTER.revealed(reply, 3.0, RATE) == recorded
