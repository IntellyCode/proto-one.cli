import threading
from collections.abc import Callable

from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    PartialTranscript,
    SpeakerLabelled,
    StopRequested,
    TurnRecorded,
    WorkerEvent,
)
from jarvis.ui.transcript_printer import TranscriptPrinter
from tests.contracts.samples import (
    CORRECTION,
    HEARTBEAT_RECORD,
    SPEAKER_LABEL,
    TS,
    TURN_RECORD,
    WORKER_TASK_RECORD,
)

PRINTER = TranscriptPrinter()
Row = list[tuple[str, str]]
Rows = list[Row]
JARVIS = CORRECTION.model_copy(
    update={"raw_span": "Jervis", "term": "Jarvis", "start": 4, "end": 10}
)


def worker_event(**fields) -> WorkerEvent:
    record = WORKER_TASK_RECORD
    return WorkerEvent(
        ts=TS,
        task_id=record.task_id,
        conversation_id=record.conversation_id,
        origin_turn_id=record.origin_turn_id,
        kind=record.kind,
        status="done",
        effort=record.effort,
        summary=f"done: {record.question}",
        core="Core 1",
        speech=record.speech,
        detail=record.detail,
        sources=["AmbiguityWiki/aversion.md", "https://example.org/paper"],
        priority=3,
        cost_usd=0.42,
        error=None,
        **fields,
    )


def test_voice_turns_print_with_their_speaker():
    user = TURN_RECORD.model_copy(update={"speaker": "user", "text": "What is ambiguity?"})
    assert PRINTER.format(TurnRecorded(ts=TS, record=user)) == "You: What is ambiguity?"
    assistant = TurnRecorded(ts=TS, record=TURN_RECORD)
    assert PRINTER.format(assistant) == "Jarvis: Here is the answer."


def test_a_voice_turn_prints_under_its_speaker_label():
    printer = TranscriptPrinter()
    label = SPEAKER_LABEL.model_copy(update={"display": "Angela"})
    assert printer.format(SpeakerLabelled(ts=TS, utterance_id="U-1", label=label)) is None
    user = TURN_RECORD.model_copy(
        update={"speaker": "user", "text": "Hello.", "utterance_id": "U-1"}
    )
    assert printer.format(TurnRecorded(ts=TS, record=user)) == "Angela: Hello."
    other = user.model_copy(update={"utterance_id": "U-2"})
    assert printer.format(TurnRecorded(ts=TS, record=other)) == "You: Hello."


def test_the_partial_wraps_over_the_latest_three_rows():
    text = "one two three four five six seven eight nine"
    rows = PRINTER.partial_rows([("", text[:20]), ("class:corrected", text[20:])], 12)
    plain = ["".join(piece for _, piece in row) for row in rows]
    assert plain == ["three four", "five six", "seven eight", "nine"][-3:]
    assert all(len(row) <= 12 for row in plain)
    assert ("class:corrected", "nine") in rows[-1]


def test_a_word_longer_than_the_row_breaks_at_the_width():
    rows = PRINTER.partial_rows([("", "x" * 25)], 10)
    assert ["".join(piece for _, piece in row) for row in rows] == ["x" * 10, "x" * 10, "x" * 5]


def test_segments_mark_each_corrected_span():
    assert PRINTER.segments("Ask Jarvis.", [JARVIS]) == [
        ("", "Ask "),
        ("class:corrected", "Jarvis"),
        ("", "."),
    ]


def test_a_voice_turn_prints_corrected_spans_with_no_extra_characters():
    user = TURN_RECORD.model_copy(
        update={"speaker": "user", "text": "Ask Jarvis.", "corrections": [JARVIS]}
    )
    assert PRINTER.format(TurnRecorded(ts=TS, record=user)) == "You: Ask Jarvis."


def test_the_partial_cut_keeps_each_segment_style():
    line = PRINTER.partial_segments(
        [("", "one two three "), ("class:corrected", "Jarvis")], 20
    )
    assert line[-1] == ("class:corrected", "Jarvis")
    assert "".join(text for _, text in line) == "  ... … three Jarvis"


def test_text_turns_print_nothing():
    typed = TURN_RECORD.model_copy(update={"channel": "text"})
    assert PRINTER.format(TurnRecorded(ts=TS, record=typed)) is None


def test_partials_print_nothing():
    partial = PartialTranscript(ts=TS, utterance_id="U-1", text="what is", words=[])
    assert PRINTER.format(partial) is None


def test_partial_line_fits_the_width():
    short = PRINTER.partial_segments([("", "what is")], 80)
    assert "".join(text for _, text in short) == "  ... what is"
    line = "".join(
        text for _, text in PRINTER.partial_segments([("", "one two three four five six")], 20)
    )
    assert line == "  ... …four five six"
    assert len(line) == 20


def test_finished_task_prints_detail_and_every_source():
    lines = PRINTER.format(worker_event()).splitlines()
    assert lines[0].startswith("[task] Core 1 done: ") and "$" not in lines[0]
    assert lines[1:] == [
        "Long form detail.",
        "  source: AmbiguityWiki/aversion.md",
        "  source: https://example.org/paper",
    ]


def test_failed_task_prints_its_error():
    event = worker_event().model_copy(
        update={"status": "failed", "error": "TimeoutError: slow", "cost_usd": None}
    )
    assert PRINTER.format(event).splitlines()[1] == "  error: TimeoutError: slow"


def test_heartbeat_and_maintenance_print_one_line():
    tick = HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD)
    assert PRINTER.format(tick) == (
        "[heartbeat] finding PoliticalRiskWiki/index.md: A new link between two pages."
    )
    finished = MaintenanceFinished(
        ts=TS, role="sleep_agent", job_id="C-1", summary="2 fact.add", cost_usd=0.01
    )
    assert PRINTER.format(finished) == "[sleep_agent] 2 fact.add"


def test_the_reply_reveals_each_clause_across_its_seconds():
    reply = [("one two three four", 10.0, 2.0)]
    assert PRINTER.revealed(reply, 10.0) == ""
    assert PRINTER.revealed(reply, 11.0) == "one two"
    assert PRINTER.revealed(reply, 12.0) == "one two three four"
    reply += [("five six", 12.0, None), ("seven eight", 12.5, 1.0)]
    assert PRINTER.revealed(reply, 12.5) == "one two three four five six"
    assert PRINTER.revealed(reply, 13.0) == "one two three four five six seven"


def test_a_clause_of_unknown_length_shows_whole_at_its_start():
    assert PRINTER.revealed([("five six seven", 3.0, None)], 3.0) == "five six seven"


def test_other_events_print_nothing():
    assert PRINTER.format(StopRequested(ts=TS, source="key")) is None


def test_spoken_clause_carries_the_assistant_prefix():
    assert PRINTER.spoken("Hello Denis.") == "Jarvis: Hello Denis."


def _daemon_rows(call: Callable[[], Rows]) -> tuple[threading.Thread, list[Rows]]:
    result: list[Rows] = []
    thread = threading.Thread(target=lambda: result.append(call()), daemon=True)
    thread.start()
    thread.join(2)
    return thread, result


def test_partial_rows_ends_at_zero_width():
    word = "abcdefghij"
    thread, result = _daemon_rows(
        lambda: PRINTER.partial_rows([("", word)], 0, rows=len(word))
    )
    assert not thread.is_alive()
    (rows,) = result
    assert "".join(piece for row in rows for _, piece in row) == word


def test_partial_rows_ends_at_negative_width():
    word = "abcdefghij"
    thread, result = _daemon_rows(
        lambda: PRINTER.partial_rows([("", word)], -3, rows=len(word))
    )
    assert not thread.is_alive()
    (rows,) = result
    assert "".join(piece for row in rows for _, piece in row) == word
