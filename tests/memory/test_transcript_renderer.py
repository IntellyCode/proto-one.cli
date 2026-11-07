from datetime import datetime

from jarvis.contracts import Memory, PresenceRollup
from jarvis.memory.transcript_renderer import TranscriptRenderer
from tests.memory.samples import turn
from tests.sleep.samples import TIDE_TASKS, TIDE_TURNS, task


def clock(ts: float) -> str:
    return f"{datetime.fromtimestamp(ts):%H:%M}"


def test_render_with_and_without_ids():
    turns = [
        turn("T-1", "C-1", 1.0, "What is ambiguity aversion?", speaker="user"),
        turn("T-2", "C-1", 2.0, "A preference for known risks.", speaker="assistant"),
    ]
    renderer = TranscriptRenderer()
    assert renderer.render(turns) == (
        "[T-1] user: What is ambiguity aversion?\n[T-2] assistant: A preference for known risks."
    )
    assert renderer.render(turns, with_ids=False) == (
        "user: What is ambiguity aversion?\nassistant: A preference for known risks."
    )


def test_render_marks_task_starts_and_delivered_answers():
    lines = TranscriptRenderer().render(TIDE_TURNS, TIDE_TASKS).split("\n")
    assert len(lines) == 10
    assert lines[3] == (
        "    started task K-WMK (effort medium): How do the harmonic tide and the spectral "
        "tide model differ?"
    )
    assert lines[6] == (
        "    started task K-4Z2 (effort high): Can storm surges explain the higher spring "
        "tides?"
    )
    assert lines[8].startswith("[T-WFR] assistant (delivered answer of task K-WMK): The harmonic")
    assert lines[9].startswith("[T-KSC] assistant (delivered answer of task K-4Z2): Probably")
    assert TranscriptRenderer().render(TIDE_TURNS[6:7], with_ids=False).startswith(
        "assistant (delivered answer of task K-WMK): The harmonic"
    )


def test_records_list_status_times_and_delivery():
    queued = task("K-Q", "T-KWR", "Is it raining?", status="queued", started_ts=None,
                  finished_ts=None)
    records = TranscriptRenderer().records([*TIDE_TASKS, queued], TIDE_TURNS)
    assert records.split("\n") == [
        f"K-WMK | done | started {clock(7_048.0)} | finished {clock(7_093.0)} | delivered in T-WFR"
        " | How do the harmonic tide and the spectral tide model differ?",
        f"K-4Z2 | done | started {clock(7_089.0)} | finished {clock(7_184.0)} | delivered in T-KSC"
        " | Can storm surges explain the higher spring tides?",
        "K-Q | queued | started - | finished - | delivered in - | Is it raining?",
    ]
    assert TranscriptRenderer().records([], TIDE_TURNS) == "none"


def test_evidence_holds_transcript_records_and_stored_memories():
    stored = Memory(
        id="M-1",
        kind="note",
        text="Denis read both answers.",
        attrs={"about": "outcome", "quote": "I read those answers.", "turn_id": "T-KSC"},
        importance=0.9,
        last_accessed_ts=1.0,
        created_ts=1.0,
        valid_from=1.0,
        valid_to=None,
        supersedes_id=None,
        status="active",
        source_turn_ids=["T-KSC"],
        scope=None,
    )
    rollup = PresenceRollup(
        ts=7_080.0,
        window_start=7_020.0,
        present_fraction=1.0,
        dominant_activity="sitting",
        mean_valence=0.2,
        mean_arousal=None,
        n_frames_with_face=30,
    )
    renderer = TranscriptRenderer()
    evidence = renderer.evidence(TIDE_TURNS, TIDE_TASKS, [stored], [rollup])
    assert evidence.startswith(f"Transcript:\n{renderer.render(TIDE_TURNS, TIDE_TASKS)}\n\n")
    assert (
        "Presence during the conversation, one line per minute:\n"
        f"{clock(7_020.0)} present 1.0, activity sitting, valence 0.2, arousal None\n\n"
    ) in evidence
    assert f"Task records, current status:\n{renderer.records(TIDE_TASKS, TIDE_TURNS)}" in evidence
    assert evidence.endswith(
        "Memories Jarvis stored from this conversation:\n[M-1] note: Denis read both answers."
    )
    assert renderer.presence([]) == "none"
    assert renderer.notes([stored]) == (
        '[M-1] about outcome, from turn T-KSC: Denis read both answers. Quote: "I read those '
        'answers."'
    )
    assert renderer.notes([]) == "none"
