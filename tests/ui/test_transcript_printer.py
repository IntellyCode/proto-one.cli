from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    PartialTranscript,
    StopRequested,
    TurnRecorded,
    WorkerEvent,
)
from jarvis.ui.transcript_printer import TranscriptPrinter
from tests.contracts.samples import (
    CORRECTION,
    HEARTBEAT_RECORD,
    TS,
    TURN_RECORD,
    WORKER_TASK_RECORD,
)

PRINTER = TranscriptPrinter()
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
        summary=f"{record.task_id} done: {record.question}",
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
    assert lines[0].startswith("[task] K-1 done: ") and lines[0].endswith("($0.420)")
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


def test_other_events_print_nothing():
    assert PRINTER.format(StopRequested(ts=TS, source="key")) is None


def test_spoken_clause_carries_the_assistant_prefix():
    assert PRINTER.spoken("Hello Denis.") == "Jarvis: Hello Denis."
