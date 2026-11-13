import pytest

from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.turn_log import TurnLog
from tests.contracts.samples import LEXICON_ALIAS, LEXICON_REVISION, LEXICON_TERM, TURN_RECORD_V2
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import corrupt, count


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


async def applied_event(store: LexiconStore, database: Database) -> str:
    await store.upsert_term(LEXICON_TERM)
    await TurnLog(database, FakeEmbedder()).append(TURN_RECORD_V2)
    [event_id] = await database.run(
        lambda connection: [
            row[0] for row in connection.execute("SELECT event_id FROM lexicon_events")
        ]
    )
    return event_id


async def event_outcome(database: Database) -> str:
    return await database.run(
        lambda connection: connection.execute("SELECT outcome FROM lexicon_events").fetchone()[0]
    )


async def test_mark_undone_sets_the_event_outcome(
    store: LexiconStore, database: Database, conversations
):
    await store.mark_undone([await applied_event(store, database)])
    assert await event_outcome(database) == "undone"


async def test_mark_undone_rejects_an_absent_event(store: LexiconStore):
    with pytest.raises(ValueError, match="E-404"):
        await store.mark_undone(["E-404"])


async def test_mark_undone_rolls_back_an_outcome_changed_on_write(
    store: LexiconStore, database: Database, conversations
):
    event_id = await applied_event(store, database)
    await corrupt(database, "lexicon_events", "UPDATE", "outcome = 'applied'")
    with pytest.raises(LostWriteError) as error:
        await store.mark_undone([event_id])
    assert (error.value.table, error.value.ids) == ("lexicon_events", [event_id])
    assert await event_outcome(database) == "applied"


@pytest.mark.parametrize(
    ("term_ids", "alias_ids"),
    [(["L-404"], [LEXICON_ALIAS.alias_id]), ([LEXICON_TERM.term_id], ["AL-404"])],
)
async def test_record_hits_rejects_an_absent_term_or_alias(
    store: LexiconStore, term_ids: list[str], alias_ids: list[str]
):
    await store.upsert_term(LEXICON_TERM)
    await store.upsert_alias(LEXICON_ALIAS)
    with pytest.raises(ValueError, match="404"):
        await store.record_hits(term_ids, alias_ids, 5.0)
    [term] = await store.terms("owner", ["active"])
    assert term.hits == LEXICON_TERM.hits


@pytest.mark.parametrize("table", ["lexicon_terms", "lexicon_aliases"])
async def test_record_hits_rolls_back_a_count_changed_on_write(
    store: LexiconStore, database: Database, table: str
):
    await store.upsert_term(LEXICON_TERM)
    await store.upsert_alias(LEXICON_ALIAS)
    await corrupt(database, table, "UPDATE", "hits = hits + 1")
    with pytest.raises(LostWriteError) as error:
        await store.record_hits([LEXICON_TERM.term_id], [LEXICON_ALIAS.alias_id], 5.0)
    assert error.value.table == table
    [term] = await store.terms("owner", ["active"])
    [alias] = await store.aliases("owner", ["candidate"])
    assert (term.hits, alias.hits) == (LEXICON_TERM.hits, LEXICON_ALIAS.hits)


async def test_upsert_term_rolls_back_a_term_changed_on_write(
    store: LexiconStore, database: Database
):
    await corrupt(database, "lexicon_terms", "INSERT", "term = 'other'")
    with pytest.raises(LostWriteError) as error:
        await store.upsert_term(LEXICON_TERM)
    assert (error.value.table, error.value.ids) == ("lexicon_terms", [LEXICON_TERM.term_id])
    assert await count(database, "lexicon_terms") == 0


async def test_upsert_alias_rolls_back_an_alias_changed_on_write(
    store: LexiconStore, database: Database
):
    await store.upsert_term(LEXICON_TERM)
    await corrupt(database, "lexicon_aliases", "INSERT", "alias = 'other'")
    with pytest.raises(LostWriteError) as error:
        await store.upsert_alias(LEXICON_ALIAS)
    assert (error.value.table, error.value.ids) == ("lexicon_aliases", [LEXICON_ALIAS.alias_id])
    assert await count(database, "lexicon_aliases") == 0


async def test_append_revision_rolls_back_a_revision_changed_on_write(
    store: LexiconStore, database: Database
):
    await corrupt(database, "lexicon_revisions", "INSERT", "reason = 'other'")
    with pytest.raises(LostWriteError) as error:
        await store.append_revision(LEXICON_REVISION)
    assert (error.value.table, error.value.ids) == ("lexicon_revisions", [LEXICON_REVISION.rev_id])
    assert await count(database, "lexicon_revisions") == 0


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
