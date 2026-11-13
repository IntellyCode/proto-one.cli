from datetime import datetime

from jarvis.contracts import Memory, Person, PresenceRollup
from jarvis.memory.transcript_renderer import TranscriptRenderer
from jarvis.signals.signal_parser import SignalParser
from tests.fakes.owner import owner
from tests.memory.samples import turn
from tests.sleep.samples import TIDE_TASKS, TIDE_TURNS, task


def clock(ts: float) -> str:
    return f"{datetime.fromtimestamp(ts):%H:%M}"


def test_render_labels_the_owner_by_the_name_at_each_render():
    named = owner(None)
    renderer = TranscriptRenderer(named)
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="owner")]
    assert renderer.render(turns, with_ids=False) == "[Person: the owner]: Hello."
    named.name = "Denis"
    assert renderer.render(turns, with_ids=False) == "[Person: Denis]: Hello."


def test_render_writes_paradigm_lines_with_and_without_ids():
    turns = [
        turn("T-1", "C-1", 1.0, "What is ambiguity aversion?", speaker="user"),
        turn("T-2", "C-1", 2.0, "A preference for known risks.", speaker="assistant"),
    ]
    renderer = TranscriptRenderer(owner())
    assert renderer.render(turns) == (
        "[Person: Denis]: [T-1] What is ambiguity aversion?\n"
        "[Said aloud]: [T-2] A preference for known risks."
    )
    assert renderer.render(turns, with_ids=False) == (
        "[Person: Denis]: What is ambiguity aversion?\n[Said aloud]: A preference for known risks."
    )


def test_a_typed_turn_opens_with_the_typed_mark():
    turns = [
        turn("T-1", "C-1", 1.0, "hello", speaker="user", channel="text", person_id="owner")
    ]
    assert TranscriptRenderer(owner()).render(turns).endswith(
        "[T-1] (typed at the keyboard) hello"
    )


def test_a_spoken_turn_carries_no_typed_mark():
    turns = [
        turn("T-1", "C-1", 1.0, "hello", speaker="user", channel="voice", person_id="owner")
    ]
    assert "typed" not in TranscriptRenderer(owner()).render(turns)


def test_an_assistant_turn_on_the_text_channel_carries_no_typed_mark():
    turns = [turn("T-1", "C-1", 1.0, "hello", speaker="assistant", channel="text")]
    assert "typed" not in TranscriptRenderer(owner()).render(turns)


def test_render_labels_each_person_by_name_or_guest_number():
    persons = [
        Person(person_id="P-L", name="Varga", guest_number=1, created_ts=1.0,
               last_spoken_ts=None),
        Person(person_id="P-G", name=None, guest_number=2, created_ts=2.0, last_spoken_ts=None),
    ]
    turns = [
        turn("T-1", "C-1", 1.0, "This is my colleague.", speaker="user", person_id="owner"),
        turn("T-2", "C-1", 2.0, "Hello.", speaker="user", person_id="P-L"),
        turn("T-3", "C-1", 3.0, "Hi there.", speaker="user", person_id="P-G"),
    ]
    lines = TranscriptRenderer(owner()).render(turns, with_ids=False, persons=persons)
    assert lines == (
        "[Person: Denis]: This is my colleague.\n[Person: Varga]: Hello.\n[Guest 2]: Hi there."
    )
    assert [(line.tag, line.label) for line in SignalParser().parse(lines)] == [
        ("Person", "Denis"),
        ("Person", "Varga"),
        ("Guest", "2"),
    ]


def test_persons_outside_the_store_read_as_guests_lettered_by_first_appearance():
    turns = [
        turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="PN-B"),
        turn("T-2", "C-1", 2.0, "Hi.", speaker="user", person_id="PN-A"),
        turn("T-3", "C-1", 3.0, "Welcome.", speaker="user", person_id="owner"),
        turn("T-4", "C-1", 4.0, "Thanks.", speaker="user", person_id="PN-B"),
    ]
    lines = TranscriptRenderer(owner()).render(turns, with_ids=False)
    assert lines == (
        "[Guest A]: Hello.\n[Guest B]: Hi.\n[Person: Denis]: Welcome.\n[Guest A]: Thanks."
    )


def test_a_guest_introduced_later_reads_by_name_on_every_turn():
    angela = Person(
        person_id="PN-A", name="Angela", guest_number=3, created_ts=1.0, last_spoken_ts=None
    )
    turns = [
        turn("T-1", "C-1", 1.0, "I am Angela.", speaker="user", person_id="PN-A"),
        turn("T-2", "C-1", 2.0, "Nice to meet you.", speaker="user", person_id="PN-A"),
    ]
    lines = TranscriptRenderer(owner()).render(turns, with_ids=False, persons=[angela])
    assert lines == "[Person: Angela]: I am Angela.\n[Person: Angela]: Nice to meet you."


def test_a_forgotten_person_reads_as_a_guest():
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="P-GONE")]
    assert TranscriptRenderer(owner()).render(turns, with_ids=False) == "[Guest A]: Hello."


def test_render_marks_task_starts_and_delivered_answers():
    lines = TranscriptRenderer(owner()).render(TIDE_TURNS, TIDE_TASKS).split("\n")
    assert len(lines) == 10
    assert lines[3] == (
        "[Task]: started task K-WMK (effort medium): How do the harmonic tide and the "
        "spectral tide model differ?"
    )
    assert lines[6] == (
        "[Task]: started task K-4Z2 (effort high): Can storm surges explain the higher "
        "spring tides?"
    )
    assert lines[8].startswith("[Said aloud]: [T-WFR] (delivered answer of task K-WMK) The harmonic")
    assert lines[9].startswith("[Said aloud]: [T-KSC] (delivered answer of task K-4Z2) Probably")
    assert TranscriptRenderer(owner()).render(TIDE_TURNS[6:7], with_ids=False).startswith(
        "[Said aloud]: (delivered answer of task K-WMK) The harmonic"
    )


def test_records_list_status_times_and_delivery():
    queued = task("K-Q", "T-KWR", "Is it raining?", status="queued", started_ts=None,
                  finished_ts=None)
    records = TranscriptRenderer(owner()).records([*TIDE_TASKS, queued], TIDE_TURNS)
    assert records.split("\n") == [
        f"K-WMK | done | started {clock(7_048.0)} | finished {clock(7_093.0)} | delivered in T-WFR"
        " | How do the harmonic tide and the spectral tide model differ?",
        f"K-4Z2 | done | started {clock(7_089.0)} | finished {clock(7_184.0)} | delivered in T-KSC"
        " | Can storm surges explain the higher spring tides?",
        "K-Q | queued | started - | finished - | delivered in - | Is it raining?",
    ]
    assert TranscriptRenderer(owner()).records([], TIDE_TURNS) == "none"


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
    renderer = TranscriptRenderer(owner())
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
