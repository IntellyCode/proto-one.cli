import json

import pytest

from jarvis.config import JarvisConfig
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import AliasLedger
from jarvis.lexicon.curation_state import SHARED, THROUGH, THROUGH_IDS, CurationState
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from tests.lexicon.samples import alias, term


@pytest.fixture
def guard(config: JarvisConfig, ordinary: OrdinaryWords) -> AliasGuard:
    return AliasGuard(config.lexicon, ordinary, config.words)


@pytest.fixture
def state(store: MemoryStore, guard: AliasGuard) -> CurationState:
    return CurationState(store, AliasLedger(store), guard, "claude-sonnet-4-5")


async def test_load_reads_the_shared_terms_and_every_persons_aliases(
    state: CurationState, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await store.lexicon.upsert_alias(alias("Jervis", "L-Jarvis", "active"))
    await state.load()
    assert list(state.terms) == ["L-Jarvis"]
    assert state.term("Jarvis") is not None
    assert state.alias("owner", "Jervis", state.terms["L-Jarvis"]) is not None


async def test_term_matches_a_stored_spelling_by_its_spelling_key(
    state: CurationState, store: MemoryStore
):
    await store.lexicon.upsert_term(term("Gilboa"))
    await state.load()
    assert state.term("Jilbo") is None
    assert state.term("gilboa").term == "Gilboa"


async def test_alias_of_an_unknown_span_is_none(state: CurationState, store: MemoryStore):
    await store.lexicon.upsert_term(term("Jarvis"))
    await state.load()
    assert state.alias("owner", "Zorblick", state.terms["L-Jarvis"]) is None


async def test_put_term_and_put_alias_commit_their_rows(state: CurationState, store: MemoryStore):
    await state.load()
    stored = term("Jarvis")
    state.put_term(stored)
    state.put_alias(alias("Jervis", "L-Jarvis", "candidate"))
    await state.commit([])
    [active] = await store.lexicon.terms(SHARED, ["active"])
    [candidate] = await store.lexicon.aliases("owner", ["candidate"])
    assert (active.term, candidate.alias) == ("Jarvis", "Jervis")


async def test_revise_stages_a_revision_with_the_pass_model(
    state: CurationState, store: MemoryStore
):
    await state.load()
    state.revise("owner", "AL-1", "propose_alias", "curator", "Owner's correction.", [], 0.8, "R-1")
    state.revise("owner", "AL-1", "undo", "owner", "Heard right.", [], None, None)
    await state.commit([])
    rows = await store.database.run(
        lambda connection: connection.execute(
            "SELECT op, model FROM lexicon_revisions ORDER BY rowid"
        ).fetchall()
    )
    assert [tuple(row) for row in rows] == [
        ("propose_alias", "claude-sonnet-4-5"),
        ("undo", None),
    ]


async def test_commit_writes_the_hits_and_both_watermark_keys(
    state: CurationState, store: MemoryStore
):
    await state.load()
    stored = term("Jarvis")
    state.put_term(stored)
    await state.commit([([stored.term_id], [], 100.0)], 100.0, ["T-1"])
    [counted] = await store.lexicon.terms(SHARED, ["active"])
    assert counted.hits == 1
    assert await store.kv.get(THROUGH) == "100.0"
    assert json.loads(await store.kv.get(THROUGH_IDS)) == ["T-1"]


async def test_commit_without_a_watermark_keeps_the_stored_keys(
    state: CurationState, store: MemoryStore
):
    await store.kv.set(THROUGH, "100.0")
    await store.kv.set(THROUGH_IDS, '["T-1"]')
    await state.load()
    await state.commit([])
    assert await store.kv.get(THROUGH) == "100.0"
    assert await store.kv.get(THROUGH_IDS) == '["T-1"]'
