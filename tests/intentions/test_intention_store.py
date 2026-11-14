from jarvis.contracts import Intention
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from tests.contracts.samples import INTENTION


def intention(intention_id: str, **fields) -> Intention:
    """Returns the sample intention with `intention_id` and `fields`."""
    return INTENTION.model_copy(update={"intention_id": intention_id, **fields})


async def test_due_returns_only_open_clock_intentions_past_their_time(database: Database):
    store = IntentionStore(database)
    due = intention("I-1", due_ts=1_000.0)
    later = intention("I-2", due_ts=2_000.0)
    cue = intention("I-3", trigger="cue", due_ts=None, cue="the grant comes up")
    both = intention("I-4", trigger="both", due_ts=900.0, cue="the grant comes up")
    done = intention("I-5", due_ts=900.0, status="done")
    for record in (due, later, cue, both, done):
        await store.add(record)
    assert await store.due(1_500.0) == [both, due]


async def test_close_changes_an_open_row_once(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1"))
    assert await store.close("I-1", "done", 2_000.0)
    assert not await store.close("I-1", "dropped", 3_000.0)
    assert await store.open() == []
    assert not await store.close("I-404", "done", 3_000.0)


async def test_night_returns_only_open_night_questions(database: Database):
    store = IntentionStore(database)
    first = intention(
        "I-1", kind="night", trigger="night", due_ts=None, cue=None, created_ts=1_000.0
    )
    second = intention(
        "I-2", kind="night", trigger="night", due_ts=None, cue=None, created_ts=1_001.0
    )
    closed = intention(
        "I-3",
        kind="night",
        trigger="night",
        due_ts=None,
        cue=None,
        status="done",
        created_ts=1_002.0,
    )
    clock = intention("I-4", due_ts=1_003.0)
    for record in (closed, second, clock, first):
        await store.add(record)
    assert await store.night() == [first, second]


async def test_curiosity_lists_open_curiosity_intentions_newest_first(database: Database):
    store = IntentionStore(database)
    older = intention(
        "I-1", kind="curiosity", trigger="curiosity", due_ts=None, cue=None, created_ts=1_000.0
    )
    newer = intention(
        "I-2", kind="curiosity", trigger="curiosity", due_ts=None, cue=None, created_ts=1_001.0
    )
    say = intention("I-3", due_ts=1_002.0)
    dropped = intention(
        "I-4",
        kind="curiosity",
        trigger="curiosity",
        due_ts=None,
        cue=None,
        status="dropped",
        created_ts=1_003.0,
    )
    for record in (older, say, dropped, newer):
        await store.add(record)
    assert await store.curiosity() == [newer, older]


async def test_curiosity_closed_since_returns_closed_curiosity_latest_first(database: Database):
    store = IntentionStore(database)
    first = intention(
        "I-1", kind="curiosity", trigger="curiosity", due_ts=None, cue=None, created_ts=1_000.0
    )
    second = intention(
        "I-2", kind="curiosity", trigger="curiosity", due_ts=None, cue=None, created_ts=1_001.0
    )
    standing = intention(
        "I-3", kind="curiosity", trigger="curiosity", due_ts=None, cue=None, created_ts=1_002.0
    )
    say = intention("I-4", due_ts=1_003.0)
    for record in (first, second, standing, say):
        await store.add(record)
    await store.close("I-1", "done", 100.0)
    await store.close("I-2", "dropped", 300.0)
    await store.close("I-4", "done", 400.0)
    since_50 = await store.curiosity_closed_since(50.0)
    since_200 = await store.curiosity_closed_since(200.0)
    assert [record.intention_id for record in since_50] == ["I-2", "I-1"]
    assert [record.intention_id for record in since_200] == ["I-2"]


async def test_attach_task_closes_the_question_with_its_task(database: Database):
    store = IntentionStore(database)
    question = intention(
        "I-1", kind="night", trigger="night", due_ts=None, cue=None, created_ts=1_000.0
    )
    await store.add(question)
    assert await store.attach_task("I-1", "K-1", 2_000.0)
    assert not await store.attach_task("I-1", "K-2", 3_000.0)

    def row(connection):
        return connection.execute(
            "SELECT status, task_id, done_ts FROM intentions WHERE intention_id = 'I-1'"
        ).fetchone()

    assert tuple(await database.run(row)) == ("done", "K-1", 2_000.0)
    assert await store.night() == []


async def test_a_night_question_never_comes_due_on_the_clock(database: Database):
    store = IntentionStore(database)
    await store.add(
        intention("I-1", kind="night", trigger="night", due_ts=1_000.0, cue=None)
    )
    assert await store.due(9_000.0) == []


async def test_due_between_returns_clock_intentions_inside_the_bounds(database: Database):
    store = IntentionStore(database)
    at_start = intention("I-1", due_ts=1_000.0)
    both = intention("I-2", trigger="both", due_ts=1_100.0, cue="the grant comes up")
    late = intention("I-3", due_ts=1_200.0)
    night = intention("I-4", kind="night", trigger="night", due_ts=1_050.0, cue=None)
    for record in (late, both, night, at_start):
        await store.add(record)
    assert await store.due_between(1_000.0, 1_100.0) == [at_start, both]
