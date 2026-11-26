from jarvis.contracts import ExchangeRecorded, TurnRecorded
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


def test_the_reply_reveals_each_clause_across_its_seconds():
    reply = [("one two three four", 10.0, 2.0)]
    assert PRINTER.revealed(reply, 10.0) == ""
    assert PRINTER.revealed(reply, 11.0) == "one two"
    assert PRINTER.revealed(reply, 12.0) == "one two three four"
    reply += [("five six", 12.0, None), ("seven eight", 12.5, 1.0)]
    assert PRINTER.revealed(reply, 12.5) == "one two three four five six"
    assert PRINTER.revealed(reply, 13.0) == "one two three four five six seven"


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




def test_tool_calls_read_the_action_lines_of_an_exchange():
    event = ExchangeRecorded(
        ts=TS,
        conversation_id="c",
        turn_id="t",
        lines=[
            "[Heard]: hi",
            '[Action]: note({"text": "a) -> b"}) -> saved   ok',
            "[Said aloud]: done",
        ],
    )
    assert PRINTER.tool_calls(event) == [("note", '{"text": "a) -> b"}', "saved   ok")]


def test_the_owner_label_is_the_printers_argument():
    assert TranscriptPrinter("Denis").live_label(None) == "Denis"
