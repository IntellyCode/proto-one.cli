import asyncio
from contextlib import suppress

from loguru import logger

from jarvis.contracts import Intention, SpeechProposal
from jarvis.intentions.intention_clock import IntentionClock
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from tests.contracts.samples import INTENTION
from tests.turns.fakes import VirtualClock

START = 1_000_000.0


class Proposals:
    """Collects the proposals the clock makes."""

    def __init__(self) -> None:
        self.made: list[SpeechProposal] = []

    async def __call__(self, proposal: SpeechProposal) -> str:
        """Records `proposal` and accepts it."""
        self.made.append(proposal)
        return "accepted"


class Delivered:
    """Returns the source refs the test marks delivered."""

    def __init__(self) -> None:
        self.refs: set[str] = set()

    async def __call__(self, since: float) -> set[str]:
        """Returns the delivered refs."""
        return set(self.refs)


def intention(intention_id: str, **fields) -> Intention:
    """Returns the sample intention with `intention_id` and `fields`."""
    return INTENTION.model_copy(update={"intention_id": intention_id, **fields})


def time_text(ts: float) -> str:
    """Returns `ts` as a plain number."""
    return f"{ts:.0f}"


async def stop(task: asyncio.Task[None]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def test_a_due_reminder_is_proposed_once_while_its_proposal_lives(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START))
    clock = VirtualClock()
    proposals = Proposals()
    runner = IntentionClock(
        store, proposals, time_text, Delivered(), clock=clock.now, sleep=clock.sleep
    )
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(60)
        await clock.advance(600)
        assert len(proposals.made) == 1
        proposal = proposals.made[0]
        assert proposal.source == "intention"
        assert proposal.source_ref == "I-1"
        assert proposal.priority == 2
        assert proposal.injection.kind == "intention"
        assert proposal.injection.lines == [
            "[Task]: a reminder you held is due: ask about the draft"
        ]
        assert (proposal.created_ts, proposal.expires_ts) == (START, START + 1800)
        assert len(await store.open()) == 1
    finally:
        await stop(task)


async def test_a_delivered_reminder_closes_as_done(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START))
    clock = VirtualClock()
    proposals = Proposals()
    delivered = Delivered()
    runner = IntentionClock(
        store, proposals, time_text, delivered, clock=clock.now, sleep=clock.sleep
    )
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        delivered.refs.add("I-1")
        await clock.advance(15)
        assert await store.open() == []
        assert len(proposals.made) == 1
    finally:
        await stop(task)


async def test_an_unheard_reminder_stays_open_and_is_proposed_again(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START))
    clock = VirtualClock()
    proposals = Proposals()
    runner = IntentionClock(
        store, proposals, time_text, Delivered(), clock=clock.now, sleep=clock.sleep
    )
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(1800)
        await clock.advance(15)
        assert len(proposals.made) == 2
        assert proposals.made[1].injection.lines == [
            "[Task]: a reminder you held is due: ask about the draft "
            f"(it was due at {time_text(START)})"
        ]
        assert len(await store.open()) == 1
    finally:
        await stop(task)


async def test_one_due_before_the_start_states_its_time(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START - 3_600.0))
    clock = VirtualClock()
    proposals = Proposals()
    runner = IntentionClock(
        store, proposals, time_text, Delivered(), clock=clock.now, sleep=clock.sleep
    )
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        assert proposals.made[0].injection.lines == [
            "[Task]: a reminder you held is due: ask about the draft "
            f"(it was due at {START - 3_600.0:.0f}, before you last started)"
        ]
    finally:
        await stop(task)


async def test_a_reminder_set_during_the_run_is_due_on_time(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START + 30.0))
    clock = VirtualClock()
    proposals = Proposals()
    runner = IntentionClock(
        store, proposals, time_text, Delivered(), clock=clock.now, sleep=clock.sleep
    )
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(15)
        await clock.advance(30)
        assert proposals.made[0].injection.lines == [
            "[Task]: a reminder you held is due: ask about the draft"
        ]
    finally:
        await stop(task)


async def test_a_failing_proposal_leaves_the_others_and_the_loop(database: Database):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START))
    await store.add(intention("I-2", due_ts=START))
    clock = VirtualClock()
    proposals = Proposals()

    async def propose(proposal: SpeechProposal) -> str:
        if proposal.source_ref == "I-1":
            raise RuntimeError("the queue is down")
        proposals.made.append(proposal)
        return "accepted"

    runner = IntentionClock(
        store, propose, time_text, Delivered(), clock=clock.now, sleep=clock.sleep
    )
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(str(message)), level="ERROR")
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(15)
        assert [proposal.source_ref for proposal in proposals.made] == ["I-2"]
        assert not task.done()
        assert any("Intention I-1 failed to fire" in message for message in messages)
    finally:
        logger.remove(sink)
        await stop(task)


async def test_a_cue_only_intention_is_never_fired_by_the_clock(database: Database):
    store = IntentionStore(database)
    await store.add(
        intention("I-1", trigger="cue", due_ts=None, cue="the grant comes up")
    )
    clock = VirtualClock()
    proposals = Proposals()
    runner = IntentionClock(
        store, proposals, time_text, Delivered(), clock=clock.now, sleep=clock.sleep
    )
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(120)
        assert proposals.made == []
        assert len(await store.open()) == 1
    finally:
        await stop(task)


async def test_a_clock_that_goes_backwards_fires_nothing_and_the_loop_continues(
    database: Database,
):
    store = IntentionStore(database)
    await store.add(intention("I-1", due_ts=START + 50.0))
    clock = VirtualClock()
    proposals = Proposals()
    backwards = iter([START, START - 100.0, START, START + 100.0])
    runner = IntentionClock(
        store,
        proposals,
        time_text,
        Delivered(),
        clock=lambda: next(backwards, START + 100.0),
        sleep=clock.sleep,
    )
    task = asyncio.create_task(runner.run())
    try:
        await clock.advance(0)
        await clock.advance(15)
        assert proposals.made == []
        assert len(await store.open()) == 1
        await clock.advance(15)
        assert len(proposals.made) == 1
        assert len(await store.open()) == 1
    finally:
        await stop(task)
