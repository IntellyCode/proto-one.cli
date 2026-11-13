import pytest

from jarvis.config import JarvisConfig
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import AliasLedger
from jarvis.lexicon.alias_lifecycle import AliasLifecycle
from jarvis.lexicon.curation_state import SHARED, CurationState
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from tests.lexicon.samples import alias, term


def evidence(conversation_id: str = "C-1", signal: str = "claude_resolved") -> dict:
    return {
        "turn_id": "T-1",
        "conversation_id": conversation_id,
        "raw_span": "Jervis",
        "signal": signal,
        "confidence": 0.8,
    }


async def revisions(store: MemoryStore) -> list[tuple[str, str]]:
    rows = await store.database.run(
        lambda connection: connection.execute(
            "SELECT op, author FROM lexicon_revisions ORDER BY rowid"
        ).fetchall()
    )
    return [tuple(row) for row in rows]


@pytest.fixture
def guard(config: JarvisConfig, ordinary: OrdinaryWords) -> AliasGuard:
    return AliasGuard(config.lexicon, ordinary, config.words)


@pytest.fixture
def state(store: MemoryStore, guard: AliasGuard) -> CurationState:
    return CurationState(store, AliasLedger(store), guard, "claude-sonnet-4-5")


@pytest.fixture
def lifecycle(
    state: CurationState, config: JarvisConfig, ordinary: OrdinaryWords
) -> AliasLifecycle:
    return AliasLifecycle(state, config.lexicon, ordinary)


async def test_add_term_stages_a_term_and_its_revision(
    state: CurationState, lifecycle: AliasLifecycle, store: MemoryStore
):
    await state.load()
    lifecycle.add_term("Gilboa", "owner_typed", "R-1")
    await state.commit([])
    [stored] = await store.lexicon.terms(SHARED, ["active", "known"])
    assert (stored.term, stored.source, stored.state) == ("Gilboa", "owner_typed", "active")
    assert await revisions(store) == [("add_term", "curator")]


async def test_support_of_a_new_span_proposes_a_candidate(
    state: CurationState, lifecycle: AliasLifecycle, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await state.load()
    lifecycle.support("owner", "Jervis", state.terms["L-Jarvis"], evidence(), "curator", "R-1")
    await state.commit([])
    [candidate] = await store.lexicon.aliases("owner", ["candidate"])
    assert (candidate.alias, candidate.n_conversations) == ("Jervis", 1)
    assert await revisions(store) == [("propose_alias", "curator")]


async def test_support_from_enough_conversations_activates_the_alias(
    state: CurationState,
    lifecycle: AliasLifecycle,
    store: MemoryStore,
    config: JarvisConfig,
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await state.load()
    for n in range(config.lexicon.accept_conversations):
        lifecycle.support(
            "owner", "Jervis", state.terms["L-Jarvis"], evidence(f"C-{n}"), "curator"
        )
    await state.commit([])
    [active] = await store.lexicon.aliases("owner", ["active"])
    assert active.n_conversations == config.lexicon.accept_conversations


async def test_an_owner_correction_activates_the_alias_at_once(
    state: CurationState, lifecycle: AliasLifecycle, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await state.load()
    lifecycle.support(
        "owner", "Jervis", state.terms["L-Jarvis"], evidence(signal="owner_corrected"), "owner"
    )
    await state.commit([])
    [active] = await store.lexicon.aliases("owner", ["active"])
    assert active.accepted_ts is not None


async def test_undos_retire_an_active_alias(
    state: CurationState,
    lifecycle: AliasLifecycle,
    store: MemoryStore,
    config: JarvisConfig,
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await store.lexicon.upsert_alias(alias("Jervis", "L-Jarvis", "active"))
    await state.load()
    for _ in range(config.lexicon.retire_undos):
        lifecycle.undo(
            "owner", "Jervis", state.terms["L-Jarvis"], evidence(signal="undo"), "curator"
        )
    await state.commit([])
    [retired] = await store.lexicon.aliases("owner", ["retired"])
    assert (retired.undone, retired.retired_reason) == (
        config.lexicon.retire_undos,
        "Jervis was meant as heard.",
    )


async def test_undos_of_an_unknown_span_block_a_fuzzy_alias(
    state: CurationState,
    lifecycle: AliasLifecycle,
    store: MemoryStore,
    config: JarvisConfig,
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await state.load()
    for _ in range(config.lexicon.retire_undos):
        lifecycle.undo(
            "owner", "Jervis", state.terms["L-Jarvis"], evidence(signal="undo"), "curator"
        )
    await state.commit([])
    [blocked] = await store.lexicon.aliases("owner", ["blocked"])
    assert blocked.undone == config.lexicon.retire_undos


async def test_promote_turns_a_known_term_active(
    state: CurationState, lifecycle: AliasLifecycle, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Mukherjee", "known", source="wiki"))
    await state.load()
    lifecycle.promote(state.terms["L-Mukherjee"], "R-1")
    await state.commit([])
    [active] = await store.lexicon.terms(SHARED, ["active"])
    assert active.term == "Mukherjee"
    assert await revisions(store) == [("promote", "curator")]


async def test_promote_keeps_an_ordinary_term_known(
    state: CurationState, lifecycle: AliasLifecycle, store: MemoryStore
):
    await store.lexicon.upsert_term(term("uncertainty", "known", source="wiki"))
    await state.load()
    lifecycle.promote(state.terms["L-uncertainty"], "R-1")
    await state.commit([])
    assert await store.lexicon.terms(SHARED, ["active"]) == []
    assert [record.term for record in await store.lexicon.terms(SHARED, ["known"])] == [
        "uncertainty"
    ]


async def test_support_of_a_blocked_alias_from_the_curator_stages_nothing(
    state: CurationState, lifecycle: AliasLifecycle, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await store.lexicon.upsert_alias(alias("Jervis", "L-Jarvis", "blocked"))
    await state.load()
    lifecycle.support("owner", "Jervis", state.terms["L-Jarvis"], evidence(), "curator")
    await state.commit([])
    [blocked] = await store.lexicon.aliases("owner", ["blocked"])
    assert (blocked.evidence, blocked.undone) == ([], 0)
    assert await revisions(store) == []
