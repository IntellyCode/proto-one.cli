from jarvis.contracts import MemoryOp
from jarvis.sleep.contested_draft import ContestedDraft
from jarvis.sleep.decision_applier import DecisionApplier
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.op_decision import OpDecision
from tests.contracts.samples import MEMORY

FACT = FactDraft(
    text="Denis drinks green tea.", subject="habits", importance=6, source_turn_ids=["T-1"]
)
OTHER = FactDraft(
    text="Denis plays the cello.", subject="habits", importance=6, source_turn_ids=["T-1"]
)


def op(name: str, target_id: str | None) -> MemoryOp:
    return MemoryOp(
        op=name, kind="fact", target_id=target_id, text="Text." if name != "archive" else None,
        importance=None, confidence=None, scope=None,
    )


def test_apply_of_an_update_builds_the_update_op():
    candidate = ContestedDraft(0, FACT, [MEMORY], [])
    ops, adds = DecisionApplier().apply(
        [OpDecision(candidate_index=0, op="update", target_id="M-1", text="New.")],
        [candidate], [FACT], [], {},
    )
    assert [(item.op, item.target_id, item.text) for item in ops] == [("update", "M-1", "New.")]
    assert adds == []


def test_apply_of_an_archive_builds_the_archive_op():
    candidate = ContestedDraft(0, FACT, [MEMORY], [])
    ops, adds = DecisionApplier().apply(
        [OpDecision(candidate_index=0, op="archive", target_id="M-1")], [candidate], [FACT], [], {}
    )
    assert [(item.op, item.target_id) for item in ops] == [("archive", "M-1")]
    assert adds == []


def test_apply_of_a_none_decision_keeps_nothing():
    candidate = ContestedDraft(0, FACT, [MEMORY], [])
    assert DecisionApplier().apply(
        [OpDecision(candidate_index=0, op="none")], [candidate], [FACT], [], {}
    ) == ([], [])


def test_apply_of_an_add_decision_builds_an_add_op():
    candidate = ContestedDraft(0, FACT, [MEMORY], [])
    ops, adds = DecisionApplier().apply(
        [OpDecision(candidate_index=0, op="add")], [candidate], [FACT], [], {}
    )
    assert ops == []
    assert [(item.op, item.text) for item in adds] == [("add", "Denis drinks green tea.")]


def test_apply_merges_a_batch_target_into_its_add_op():
    candidate = ContestedDraft(1, OTHER, [], [0])
    ops, adds = DecisionApplier().apply(
        [OpDecision(candidate_index=0, op="update", target_id="D-0", text="Merged.")],
        [candidate], [FACT, OTHER], [0], {},
    )
    assert ops == []
    assert [(item.op, item.text) for item in adds] == [("add", "Merged.")]


def test_apply_drops_a_decision_naming_an_absent_candidate():
    assert DecisionApplier().apply(
        [OpDecision(candidate_index=5, op="add")], [ContestedDraft(0, FACT, [], [])],
        [FACT], [], {},
    ) == ([], [])


def test_apply_drops_a_decision_naming_an_unknown_target():
    candidate = ContestedDraft(0, FACT, [MEMORY], [])
    assert DecisionApplier().apply(
        [OpDecision(candidate_index=0, op="archive", target_id="M-404")],
        [candidate], [FACT], [], {},
    ) == ([], [])


def test_one_per_target_keeps_the_first_op_per_target():
    ops = [op("update", "M-1"), op("archive", "M-1"), op("add", None), op("add", None)]
    kept = DecisionApplier().one_per_target(ops)
    assert [item.op for item in kept] == ["update", "add", "add"]


def test_one_per_target_of_no_ops_returns_nothing():
    assert DecisionApplier().one_per_target([]) == []
