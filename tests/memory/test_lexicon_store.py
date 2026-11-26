from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from tests.contracts.samples import LEXICON_TERM


async def test_upsert_term_round_trips_and_replaces_the_stored_term(database: Database):
    store = LexiconStore(database)
    await store.upsert_term(LEXICON_TERM)
    assert await store.terms(LEXICON_TERM.person_id, ["active"]) == [LEXICON_TERM]
    retired = LEXICON_TERM.model_copy(update={"state": "retired"})
    await store.upsert_term(retired)
    assert await store.terms(LEXICON_TERM.person_id, ["active"]) == []
    assert await store.terms(LEXICON_TERM.person_id, ["retired"]) == [retired]


async def test_aliases_are_empty_for_a_person_with_none(database: Database):
    assert await LexiconStore(database).aliases("owner", ["active", "blocked"]) == []
