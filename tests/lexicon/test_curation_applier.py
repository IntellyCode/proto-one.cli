import pytest

from jarvis.config import JarvisConfig
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import AliasLedger
from jarvis.lexicon.alias_lifecycle import AliasLifecycle
from jarvis.lexicon.curation_applier import CurationApplier
from jarvis.lexicon.curation_decision import CurationDecision
from jarvis.lexicon.curation_state import SHARED, CurationState
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from tests.lexicon.samples import alias, answer, correction, decision, term, voice
from tests.memory.samples import turn


def judged(
    turn_id: str, raw_span: str, meant: str | None, signal: str, confidence: float = 0.8
) -> CurationDecision:
    return CurationDecision.model_validate(decision(turn_id, raw_span, meant, signal, confidence))


@pytest.fixture
def guard(config: JarvisConfig, ordinary: OrdinaryWords) -> AliasGuard:
    return AliasGuard(config.lexicon, ordinary, config.listen.name)


@pytest.fixture
def state(store: MemoryStore, guard: AliasGuard) -> CurationState:
    return CurationState(store, AliasLedger(store), guard, "claude-sonnet-4-5")


@pytest.fixture
def lifecycle(
    state: CurationState, config: JarvisConfig, ordinary: OrdinaryWords
) -> AliasLifecycle:
    return AliasLifecycle(state, config.lexicon, ordinary)


@pytest.fixture
def applier(
    state: CurationState, lifecycle: AliasLifecycle, guard: AliasGuard, config: JarvisConfig
) -> CurationApplier:
    return CurationApplier(state, lifecycle, guard, config.lexicon)


async def test_a_decision_with_a_heard_span_supports_the_alias(
    state: CurationState, applier: CurationApplier, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await state.load()
    misheard = voice("T-1", "C-1", 100.0, "as Jervis, so", text="as Jarvis, so")
    answered = answer("T-2", "C-1", 102.0, "Jarvis here.")
    applier.apply(
        judged("T-1", "Jervis", "Jarvis", "claude_resolved"), misheard, answered, [], set(), "R-1"
    )
    await state.commit([])
    [candidate] = await store.lexicon.aliases("owner", ["candidate"])
    assert candidate.alias == "Jervis"


async def test_an_undo_decision_counts_against_the_alias(
    state: CurationState, applier: CurationApplier, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await store.lexicon.upsert_alias(alias("Jervis", "L-Jarvis", "active"))
    await state.load()
    fix = correction("Jervis", "L-Jarvis", "Jarvis", "AL-Jervis")
    misheard = voice("T-1", "C-1", 100.0, "as Jervis, so", text="as Jarvis, so", corrections=[fix])
    answered = answer("T-2", "C-1", 102.0, "Jarvis here.")
    applier.apply(judged("T-1", "Jervis", None, "undo"), misheard, answered, [], set(), "R-1")
    await state.commit([])
    [jervis] = await store.lexicon.aliases("owner", ["active"])
    assert jervis.undone == 1


async def test_a_typed_turn_after_the_mishearing_marks_the_signal(
    state: CurationState, applier: CurationApplier, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await state.load()
    misheard = voice("T-1", "C-1", 100.0, "as Jervis, so")
    answered = answer("T-2", "C-1", 102.0, "Jarvis here.")
    later = [turn("T-3", "C-1", 104.0, "Jarvis", speaker="user", channel="text")]
    applier.apply(
        judged("T-1", "Jervis", "Jarvis", "claude_resolved"),
        misheard,
        answered,
        later,
        set(),
        "R-1",
    )
    await state.commit([])
    [active] = await store.lexicon.aliases("owner", ["active"])
    assert [item["signal"] for item in active.evidence] == ["owner_corrected"]


async def test_a_phrase_of_the_answer_holding_a_stored_term_becomes_cited(
    state: CurationState, applier: CurationApplier, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Knightian"))
    await state.load()
    misheard = voice("T-1", "C-1", 100.0, "what is night uncertainty")
    answered = answer("T-2", "C-1", 102.0, "Knightian uncertainty is risk without odds.")
    applier.apply(
        judged("T-1", "night uncertainty", "Knightian uncertainty", "claude_resolved"),
        misheard,
        answered,
        [],
        set(),
        "R-1",
    )
    await state.commit([])
    terms = await store.lexicon.terms(SHARED, ["active", "known"])
    assert ("Knightian uncertainty", "cited") in [(t.term, t.source) for t in terms]
