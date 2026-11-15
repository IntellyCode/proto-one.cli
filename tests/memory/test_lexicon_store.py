import pytest

from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from tests.contracts.samples import LEXICON_ALIAS, LEXICON_REVISION, LEXICON_TERM


@pytest.fixture
def store(database: Database) -> LexiconStore:
    return LexiconStore(database)


async def test_terms_round_trip_and_filter_by_state(store: LexiconStore):
    known = LEXICON_TERM.model_copy(
        update={"term_id": "L-2", "term": "Mukherjee", "state": "known"}
    )
    other = LEXICON_TERM.model_copy(update={"term_id": "L-3", "person_id": "guest", "term": "Ann"})
    for term in (LEXICON_TERM, known, other):
        await store.upsert_term(term)
    assert await store.terms("owner", ["active"]) == [LEXICON_TERM]
    assert await store.terms("owner", ["active", "known"]) == [LEXICON_TERM, known]
    assert await store.terms("guest", ["active"]) == [other]


async def test_upsert_term_replaces_the_stored_term(store: LexiconStore):
    await store.upsert_term(LEXICON_TERM)
    retired = LEXICON_TERM.model_copy(update={"state": "retired", "hits": 7})
    await store.upsert_term(retired)
    assert await store.terms("owner", ["active", "retired"]) == [retired]


async def test_aliases_round_trip_with_evidence(store: LexiconStore):
    await store.upsert_term(LEXICON_TERM)
    await store.upsert_alias(LEXICON_ALIAS)
    assert await store.aliases("owner", ["candidate"]) == [LEXICON_ALIAS]
    active = LEXICON_ALIAS.model_copy(update={"state": "active", "accepted_ts": 1.0})
    await store.upsert_alias(active)
    assert await store.aliases("owner", ["candidate"]) == []
    assert await store.aliases("owner", ["active"]) == [active]


async def test_append_revision_stores_the_revision(store: LexiconStore, database: Database):
    await store.append_revision(LEXICON_REVISION)
    row = await database.run(
        lambda connection: connection.execute("SELECT * FROM lexicon_revisions").fetchone()
    )
    assert {**row, "evidence": []} == LEXICON_REVISION.model_dump()


async def test_record_hits_counts_terms_and_aliases(store: LexiconStore):
    await store.upsert_term(LEXICON_TERM)
    await store.upsert_alias(LEXICON_ALIAS)
    await store.record_hits([LEXICON_TERM.term_id], [LEXICON_ALIAS.alias_id], 5.0)
    [term] = await store.terms("owner", ["active"])
    [alias] = await store.aliases("owner", ["candidate"])
    assert (term.hits, term.last_seen_ts, alias.hits) == (LEXICON_TERM.hits + 1, 5.0, 1)


async def test_forget_person_deletes_only_that_persons_rows(
    store: LexiconStore, database: Database
):
    other_term = LEXICON_TERM.model_copy(
        update={"term_id": "L-other", "person_id": "PN-OTHER", "term": "Other"}
    )
    await store.upsert_term(LEXICON_TERM)
    await store.upsert_term(other_term)
    await store.upsert_alias(LEXICON_ALIAS)
    await store.upsert_alias(
        LEXICON_ALIAS.model_copy(
            update={
                "alias_id": "AL-other",
                "term_id": "L-other",
                "person_id": "PN-OTHER",
                "alias": "uther",
            }
        )
    )
    await store.append_revision(LEXICON_REVISION)
    await store.append_revision(
        LEXICON_REVISION.model_copy(update={"rev_id": "X-other", "person_id": "PN-OTHER"})
    )
    await database.run(
        lambda connection: connection.execute(
            "INSERT INTO lexicon_events (event_id, person_id, turn_id, raw_span, term_id, cost, "
            "method, ts) VALUES ('E-other', 'PN-OTHER', 'T-1', 'uther', 'L-other', 0.1, "
            "'alias', 1.0)"
        )
    )
    assert await store.forget_person("PN-OTHER") == 4
    assert await store.terms("PN-OTHER", ["active"]) == []
    assert await store.aliases("PN-OTHER", ["candidate"]) == []
    assert await store.terms(LEXICON_ALIAS.person_id, ["active"]) == [LEXICON_TERM]
    assert await store.aliases(LEXICON_ALIAS.person_id, ["candidate"]) == [LEXICON_ALIAS]
    revisions = await database.run(
        lambda connection: connection.execute(
            "SELECT COUNT(*) FROM lexicon_revisions WHERE person_id = 'PN-OTHER'"
        ).fetchone()[0]
    )
    assert revisions == 0
