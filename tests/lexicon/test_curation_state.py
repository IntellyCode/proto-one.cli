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
    return AliasGuard(config.lexicon, ordinary, config.listen.name)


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
