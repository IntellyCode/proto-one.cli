from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    SpeakerLabelled,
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
    assert PRINTER.format(TurnRecorded(ts=TS, record=user)) == "Unknown: What is ambiguity?"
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


def test_finished_task_prints_detail_and_every_source():
    lines = PRINTER.format(worker_event()).splitlines()
    assert lines[0].startswith("[task] Core 1 done: ") and "$" not in lines[0]
    assert lines[1:] == [
        "Long form detail.",
        "  source: AmbiguityWiki/aversion.md",
        "  source: https://example.org/paper",
    ]


def test_a_waiting_round_prints_detail_and_every_source():
    event = worker_event().model_copy(
        update={"status": "waiting", "summary": "waiting: What is due?"}
    )
    lines = PRINTER.format(event).splitlines()
    assert lines[0] == "[task] Core 1 waiting: What is due?"
    assert lines[1:] == [
        "Long form detail.",
        "  source: AmbiguityWiki/aversion.md",
        "  source: https://example.org/paper",
    ]


def test_a_quiet_event_prints_its_head_line_alone():
    event = worker_event().model_copy(
        update={
            "quiet": True,
            "summary": "waiting: the slide work",
            "speech": None,
            "detail": None,
            "sources": [],
        }
    )
    assert PRINTER.format(event) == "[task] Core 1 waiting: the slide work"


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
    assert PRINTER.format(TurnRecorded(ts=TS, record=user)) == "Unknown: Today."


def test_records_of_one_utterance_print_under_the_label_overlapping_them():
    printer = TranscriptPrinter()
    owner = SPEAKER_LABEL.model_copy(update={"start_ts": TS, "end_ts": TS + 2.0})
    guest = SPEAKER_LABEL.model_copy(
        update={
            "segment_id": "SG-2",
            "start_ts": TS + 2.0,
            "end_ts": TS + 4.0,
            "display": "Guest 1",
        }
    )
    for label in (owner, guest):
        printer.format(SpeakerLabelled(ts=TS, utterance_id="U-1", label=label))
    first = TURN_RECORD.model_copy(
        update={"speaker": "user", "utterance_id": "U-1", "t_start": TS, "t_end": TS + 1.9}
    )
    second = first.model_copy(update={"turn_id": "T-2", "t_start": TS + 2.1, "t_end": TS + 4.0})
    assert printer.speaker(first) == "Alex"
    assert printer.speaker(second) == "Guest 1"


def test_a_corrected_label_replaces_the_label_of_its_segment():
    printer = TranscriptPrinter()
    guest = SPEAKER_LABEL.model_copy(
        update={"start_ts": TS, "end_ts": TS + 0.8, "display": "Guest 1", "person_id": None}
    )
    printer.format(SpeakerLabelled(ts=TS, utterance_id="U-1", label=guest))
    owner = guest.model_copy(update={"display": "Alex", "person_id": "owner"})
    printer.format(SpeakerLabelled(ts=TS, utterance_id="U-1", label=owner))
    record = TURN_RECORD.model_copy(
        update={"speaker": "user", "utterance_id": "U-1", "t_start": TS, "t_end": TS + 0.8}
    )
    assert printer.speaker(record) == "Alex"


def test_a_turn_without_a_person_prints_as_unknown_and_an_unlabelled_one_under_its_person():
    printer = TranscriptPrinter()
    user = TURN_RECORD.model_copy(
        update={"speaker": "user", "utterance_id": "U-1", "person_id": "owner"}
    )
    assert printer.speaker(user) == "Unknown"
    printer.format(
        SpeakerLabelled(
            ts=TS, utterance_id="U-0", label=SPEAKER_LABEL.model_copy(update={"display": "Den"})
        )
    )
    assert printer.speaker(user) == "Den"
    lost = user.model_copy(update={"utterance_id": "U-0", "t_start": 900.0, "t_end": 901.0})
    assert printer.speaker(lost) == "Unknown"
