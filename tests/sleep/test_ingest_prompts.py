from jarvis.sleep.contested_draft import ContestedDraft
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.ingest_prompts import IngestPrompts
from jarvis.sleep.stance_draft import StanceDraft
from tests.contracts.samples import MEMORY
from tests.memory.samples import turn

MARKER = MEMORY.model_copy(
    update={
        "id": "N-1",
        "kind": "note",
        "text": "Remember that Moreau is the main author.",
        "attrs": {
            "turn_id": "T-2",
            "about": "fact",
            "quote": "Remember that Moreau is the main author.",
            "hint": "the main author",
        },
    }
)
TURNS = [turn(f"T-{n}", "C-1", float(n), f"Turn {n}.") for n in range(1, 10)]
FACT = FactDraft(
    text="Denis drinks green tea.", subject="habits", importance=6, source_turn_ids=["T-1"]
)
STANCE = StanceDraft(
    topic="tea", text="Tea calms the morning.", confidence=0.7,
    evidence_refs=["T-1", "T-2"], source_turn_ids=["T-1"],
)


def test_window_renders_the_hint_and_the_turns_around_the_marker():
    text = IngestPrompts.window(MARKER, TURNS)
    assert text == "the main author\nTurn 1.\nTurn 2.\nTurn 3."


def test_memories_lists_each_memory_and_none_for_an_empty_list():
    assert IngestPrompts.memories([MEMORY]) == f"[M-1] fact: {MEMORY.text}"
    assert IngestPrompts.memories([]) == "none"


def test_markers_render_each_marker_with_its_related_memories():
    text = IngestPrompts.markers([MARKER], {"N-1": [MEMORY]})
    assert (
        '[N-1] turn T-2, about fact, hint "the main author": '
        '"Remember that Moreau is the main author."' in text
    )
    assert f"    related [M-1] fact: {MEMORY.text}" in text
    assert IngestPrompts.markers([], {}) == "none"


def test_ingest_renders_every_block_and_none_without_findings():
    text = IngestPrompts.ingest("Transcript.", "Records.", "Markers.", "Names.", "Presence.", [])
    assert "Transcript:\nTranscript." in text
    assert "Task records, one line per worker task:\nRecords." in text
    assert "Names corrected during the conversation, heard form first:\nNames." in text
    assert "Heartbeat findings awaiting ingest:\nnone" in text


def test_ops_renders_a_fact_and_a_stance_with_stored_and_earlier_drafts():
    contested = [
        ContestedDraft(0, FACT, [MEMORY], []),
        ContestedDraft(1, STANCE, [MEMORY], [0]),
    ]
    text = IngestPrompts.ops(contested, [FACT, STANCE])
    assert "[0] fact about habits: Denis drinks green tea." in text
    assert (
        "[1] stance on tea, confidence 0.70, evidence T-1, T-2: Tea calms the morning." in text
    )
    assert f"    existing [M-1] confidence 0.70: {MEMORY.text}" in text
    assert "    earlier draft [D-0] fact about habits: Denis drinks green tea." in text


def test_ops_of_no_candidates_is_the_empty_header():
    assert IngestPrompts.ops([], []) == "Candidates:\n"


def test_draft_line_names_a_fact_and_a_stance():
    assert IngestPrompts.draft_line(FACT) == "fact about habits: Denis drinks green tea."
    assert IngestPrompts.draft_line(STANCE) == "stance on tea: Tea calms the morning."
