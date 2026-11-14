import asyncio
import json
from pathlib import Path

import pytest

from jarvis.contracts import GistDraft, Intention
from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome
from jarvis.heartbeat.steers import KEY, Steers
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore

NOW = 1_800_000_000.0
DAY = 86_400.0


class Clock:
    """A clock whose time a test sets."""

    def __init__(self, now: float = NOW) -> None:
        self.now = now

    def __call__(self) -> float:
        """Returns the time the test set."""
        return self.now


async def steer(store: IntentionStore, intention_id: str, text: str, created_ts: float) -> None:
    """Adds an open curiosity intention `intention_id` on `text`, created at `created_ts`."""
    await store.add(
        Intention(
            intention_id=intention_id,
            kind="curiosity",
            text=text,
            trigger="curiosity",
            due_ts=None,
            cue=None,
            status="open",
            created_ts=created_ts,
        )
    )


def outcome(
    on_subject: bool | None, cues: tuple[str, ...] = ("a", "b"), text: str = "gist"
) -> HeartbeatOutcome:
    """Returns a read outcome whose gist carries `cues` and `text`."""
    return HeartbeatOutcome(
        outcome="quiet",
        summary="The page was read.",
        question=None,
        worth_saying=False,
        importance=5,
        instruction=None,
        gist=GistDraft(text=text, cues=list(cues), relation=None, concept_slugs=[]),
        grade=None,
        appraisal=None,
        on_subject=on_subject,
    )


def make_steers(store: IntentionStore, kv: KvStore, clock: Clock) -> Steers:
    """Returns the steers over `store` and `kv`, with a three-day half-life and three dry reads."""
    return Steers(store, kv, half_life_days=3.0, dry_reads=3, clock=clock)


async def test_a_fresh_steer_stands_at_full_weight(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    standing = await make_steers(store, kv, Clock(NOW)).standing()
    assert len(standing) == 1
    assert standing[0].weight == 1.0
    assert standing[0].reads == []


async def test_weight_halves_each_half_life(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW - 3 * DAY)
    standing = await make_steers(store, kv, Clock(NOW)).standing()
    assert standing[0].weight == pytest.approx(0.5, abs=1e-9)


async def test_a_clock_before_the_creation_caps_the_weight_at_one(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW + DAY)
    standing = await make_steers(store, kv, Clock(NOW)).standing()
    assert standing[0].weight == 1.0


async def test_a_faint_steer_closes_as_faded(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW - 10 * DAY)
    steers = make_steers(store, kv, Clock(NOW))
    assert await steers.standing() == []
    assert [intention.status for intention in await store.curiosity_closed_since(0.0)] == ["done"]
    recent = await steers.recent()
    assert len(recent) == 1
    assert recent[0].closed == "faded"
    assert recent[0].closed_ts == NOW


async def test_three_judged_reads_off_the_idea_close_the_steer_as_dry(
    database: Database, kv: KvStore
):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    steers = make_steers(store, kv, Clock(NOW))
    page = Path("notes/read.md")
    for on_subject in (True, False, None, False, False):
        await steers.record("I-1", page, outcome(on_subject))
    assert await steers.standing() == []
    assert (await steers.recent())[0].closed == "dry"


async def test_one_read_on_the_idea_keeps_the_steer(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    steers = make_steers(store, kv, Clock(NOW))
    page = Path("notes/read.md")
    for on_subject in (False, False, True):
        await steers.record("I-1", page, outcome(on_subject))
    assert len(await steers.standing()) == 1


async def test_quiet_reads_count_toward_neither(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    steers = make_steers(store, kv, Clock(NOW))
    page = Path("notes/read.md")
    for _ in range(5):
        await steers.record("I-1", page, outcome(None))
    assert len(await steers.standing()) == 1


async def test_a_dropped_steer_reads_as_dropped(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    await store.close("I-1", "dropped", NOW)
    recent = await make_steers(store, kv, Clock(NOW)).recent()
    assert recent[0].closed == "dropped"


async def test_record_keeps_every_read_of_concurrent_records(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    steers = make_steers(store, kv, Clock(NOW))
    await asyncio.gather(
        *(
            steers.record("I-1", Path(f"notes/{index}.md"), outcome(True))
            for index in range(10)
        )
    )
    standing = await steers.standing()
    assert len(standing) == 1
    assert len(standing[0].reads) == 10


async def test_the_history_keeps_the_newest_twenty_reads_and_the_totals(
    database: Database, kv: KvStore
):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    steers = make_steers(store, kv, Clock(NOW))
    for index in range(1, 26):
        page = Path(f"notes/{index}.md")
        await steers.record("I-1", page, outcome(index in (1, 5, 10, 21, 25)))
    [standing] = await steers.standing()
    assert len(standing.reads) == 20
    assert standing.reads[0].page == "notes/6.md"
    assert standing.total_reads == 25
    assert standing.on_idea_reads == 5


async def test_a_round_one_state_counts_its_stored_reads(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW)
    reads = [
        {"page": f"notes/{index}.md", "ts": NOW, "on_subject": on, "cues": [], "gist": None}
        for index, on in ((1, True), (2, False), (3, False))
    ]
    await kv.set(
        KEY + "I-1", json.dumps({"reads": reads, "total": 3, "on_idea": 1, "closed": None})
    )
    steers = make_steers(store, kv, Clock(NOW))
    [standing] = await steers.standing()
    assert (standing.total_reads, standing.on_idea_reads) == (3, 1)
    await steers.record("I-1", Path("notes/4.md"), outcome(True))
    [standing] = await steers.standing()
    assert (standing.total_reads, standing.on_idea_reads) == (4, 2)


async def test_steers_stand_newest_first(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW - DAY)
    await steer(store, "I-2", "Ambiguity aversion", NOW)
    standing = await make_steers(store, kv, Clock(NOW)).standing()
    assert [record.intention_id for record in standing] == ["I-2", "I-1"]


async def test_recent_leaves_out_steers_closed_before_two_weeks(database: Database, kv: KvStore):
    store = IntentionStore(database)
    await steer(store, "I-1", "Knightian uncertainty", NOW - 20 * DAY)
    await store.close("I-1", "dropped", NOW - 15 * DAY)
    assert await make_steers(store, kv, Clock(NOW)).recent() == []
