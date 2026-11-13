from jarvis.contracts import HeartbeatRecord
from jarvis.sleep.episode_draft import EpisodeDraft
from jarvis.sleep.escalation_draft import EscalationDraft
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.memory_op_builder import MemoryOpBuilder
from jarvis.sleep.stance_draft import StanceDraft
from jarvis.workers.escalation_result import EscalationResult
from tests.contracts.samples import MEMORY, WORKER_TASK_RECORD
from tests.memory.samples import turn

TURNS = [
    turn("T-1", "C-1", 1.0, "I drink green tea.", speaker="user"),
    turn("T-2", "C-1", 2.0, "Noted.", speaker="assistant"),
]
FACT = FactDraft(
    text="Denis drinks green tea.", subject="habits", importance=6, source_turn_ids=["T-1"]
)
STANCE = StanceDraft(
    topic="tea", text="Tea calms the morning.", confidence=0.9,
    evidence_refs=["T-0", "T-1"], source_turn_ids=["T-1"],
)
FINDING = HeartbeatRecord(
    tick_id="H-1", tick_type="wiki_read", ts=1.0, page="tea.md", outcome="finding",
    summary="The page reports two urns.", question=None, importance=6,
    proposal_id=None, cost_usd=None,
)
EPISODE = EpisodeDraft(text="Denis talked about tea.", topics=["tea"], importance=6)


def test_reflection_stores_the_question_and_answer():
    op = MemoryOpBuilder.reflection(
        EscalationDraft(question="Which reading holds?", reason="conflict"),
        EscalationResult(escalation_id="K-1", answer="Both hold.", cost_usd=0.2),
        "C-1",
    )
    assert (op.kind, op.text, op.importance) == (
        "reflection", "Which reading holds?\nBoth hold.", 0.7
    )
    assert op.attrs["evidence_refs"] == ["C-1"]
    assert op.attrs["escalation_id"] == "K-1"


def test_kind_reads_a_fact_and_a_stance_draft():
    assert MemoryOpBuilder.kind(FACT) == "fact"
    assert MemoryOpBuilder.kind(STANCE) == "stance"


def test_episode_carries_the_turns_the_tasks_and_the_source():
    op = MemoryOpBuilder.episode(EPISODE, "Denis talked about tea.", TURNS,
                                 [WORKER_TASK_RECORD], "conversation")
    assert op.kind == "episode"
    assert op.text == "Denis talked about tea."
    assert op.attrs["task_ids"] == ["K-1"]
    assert op.attrs["open_task_ids"] == []
    assert (op.attrs["n_turns"], op.attrs["source"]) == (2, "conversation")
    assert op.source_turn_ids == ["T-1", "T-2"]
    assert op.importance == 0.6


def test_added_builds_a_fact_and_a_stance():
    fact = MemoryOpBuilder.added(FACT, {"T-1": "conversation"})
    assert (fact.kind, fact.importance, fact.attrs["subject"]) == ("fact", 0.6, "habits")
    stance = MemoryOpBuilder.added(STANCE, {"T-1": "conversation"})
    assert (stance.kind, stance.importance, stance.confidence) == ("stance", 0.5, 0.9)
    assert stance.attrs["evidence_refs"] == ["T-0", "T-1"]
    assert stance.attrs["revisions"] == 0


def test_added_uses_the_given_text_and_a_heartbeat_source():
    op = MemoryOpBuilder.added(FACT, {}, text="A merged fact.")
    assert op.text == "A merged fact."
    assert op.attrs["source"] == "conversation"
    heartbeat = FactDraft(
        text="Denis drinks green tea.", subject="habits", importance=6,
        source_turn_ids=["H-1"],
    )
    assert MemoryOpBuilder.added(heartbeat, {}).attrs["source"] == "heartbeat"


def test_updated_builds_a_fact_and_a_clamped_stance():
    fact = MemoryOpBuilder.updated(FACT, MEMORY, "Denis drinks tea.", {})
    assert (fact.kind, fact.target_id, fact.text) == ("fact", "M-1", "Denis drinks tea.")
    target = MEMORY.model_copy(
        update={
            "kind": "stance", "confidence": 0.5,
            "attrs": {"topic": "tea", "evidence_refs": ["T-0"], "revisions": 1},
        }
    )
    stance = MemoryOpBuilder.updated(STANCE, target, "Tea calms the morning.", {})
    assert stance.confidence == 0.7
    assert stance.attrs["evidence_refs"] == ["T-0", "T-1"]
    assert stance.attrs["revisions"] == 2


def test_updated_stance_without_a_new_evidence_ref_keeps_its_confidence():
    target = MEMORY.model_copy(
        update={
            "kind": "stance", "confidence": 0.5,
            "attrs": {"topic": "tea", "evidence_refs": ["T-0", "T-1"], "revisions": 1},
        }
    )
    stance = MemoryOpBuilder.updated(STANCE, target, "Tea calms the morning.", {})
    assert stance.confidence == 0.5


def test_episode_source_reads_worker_findings_and_conversation():
    worker = [turn("T-1", "C-1", 1.0, "Done.", task_id="K-1")]
    assert MemoryOpBuilder.episode_source(worker, {"T-1": "worker"}, []) == "worker"
    assert MemoryOpBuilder.episode_source(TURNS, {"T-1": "conversation"}, [FINDING]) == "heartbeat"
    assert MemoryOpBuilder.episode_source([], {}, []) == "conversation"


def test_turn_sources_marks_the_turns_that_delivered_a_worker_answer():
    worker = turn("T-2", "C-1", 2.0, "Done.", task_id="K-1")
    assert MemoryOpBuilder.turn_sources([TURNS[0], worker]) == {
        "T-1": "conversation", "T-2": "worker"
    }


def test_archived_retires_the_target_with_the_drafts_kind():
    op = MemoryOpBuilder.archived(STANCE, "M-1")
    assert (op.op, op.kind, op.target_id, op.text) == ("archive", "stance", "M-1", None)
