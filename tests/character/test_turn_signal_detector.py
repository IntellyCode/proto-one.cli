import asyncio

import pytest

from jarvis.character.turn_signal_detector import TurnSignalDetector
from jarvis.contracts import TurnRecorded
from tests.character.samples import seed_turns, turn
from tests.fakes.fake_embedder import FakeEmbedder
from tests.sleep.samples import until


def detector(store, bus) -> TurnSignalDetector:
    return TurnSignalDetector(bus, store.turns, store.personality, FakeEmbedder())


async def test_interrupted_assistant_turn_and_engaged_followup(store, bus):
    answer = "One assumption about the second order prior explains the premium and the curves."
    turns = [
        turn("T-1", "C-1", 1_000.0, answer, speaker="assistant", was_interrupted=True,
             interrupted_at_fraction=0.5),
        turn("T-2", "C-1", 1_010.0, "So one assumption about the prior explains the premium?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    [interruption] = await store.personality.signals(["T-1"])
    assert interruption.signal == "interruption"
    [engaged] = await store.personality.signals(["T-2"])
    assert engaged.signal == "engaged_followup"
    assert engaged.detector == "embedding"
    assert engaged.confidence >= 0.6


async def test_playing_along_is_engaged_and_stays_neutral(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "One assumption about the second order prior explains the premium and the curves.",
             speaker="assistant", humour_types=["deadpan_number"]),
        turn("T-2", "C-1", 1_010.0,
             "So one assumption about the prior explains the premium and the curves?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    [engaged] = await store.personality.signals(["T-2"])
    assert engaged.signal == "engaged_followup"
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_a_question_after_a_joke_stays_neutral(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "One assumption about the second order prior explains the premium and the curves.",
             speaker="assistant", humour_types=["deadpan_number"]),
        turn("T-2", "C-1", 1_010.0,
             "What does the assumption about the second order prior mean for the premium and the "
             "curves?", speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    assert "engaged_followup" in {
        signal.signal for signal in await store.personality.signals(["T-2"])
    }
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_an_interruption_inside_the_joke_clause_misses(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "I don't sleep, but between conversations I keep reading. Then I file what I read.",
             speaker="assistant", was_interrupted=True, interrupted_at_fraction=0.5,
             interrupted_clause_index=0,
             interrupted_clause_text="I don't sleep, but between conversations I keep reading.",
             humour_types=["absurd_juxtaposition"], humour_clause_indices=[0]),
        turn("T-2", "C-1", 1_010.0, "What do you do between conversations then?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    [missed] = await store.personality.attempts(["T-1"])
    assert missed.outcome == "missed"


async def test_an_interruption_after_the_joke_clause_is_neutral(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "I don't sleep, but between conversations I keep reading. Then I file what I read.",
             speaker="assistant", was_interrupted=True, interrupted_at_fraction=0.5,
             interrupted_clause_index=1,
             interrupted_clause_text="Then I file what I read.",
             humour_types=["absurd_juxtaposition"], humour_clause_indices=[0]),
        turn("T-2", "C-1", 1_010.0, "What do you do between conversations then?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_an_interruption_at_the_joke_clause_boundary_is_neutral(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "I don't sleep, but between conversations I keep reading. Then I file what I read.",
             speaker="assistant", was_interrupted=True, interrupted_at_fraction=1.0,
             interrupted_clause_index=0,
             interrupted_clause_text="I don't sleep, but between conversations I keep reading.",
             humour_types=["absurd_juxtaposition"], humour_clause_indices=[0]),
        turn("T-2", "C-1", 1_010.0, "What do you do between conversations then?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_an_off_record_turn_yields_no_signal(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "One assumption about the second order prior explains the premium and the curves.",
             speaker="assistant", off_record=True, was_interrupted=True,
             interrupted_at_fraction=0.5, humour_types=["deadpan_number"]),
        turn("T-2", "C-1", 1_010.0,
             "So one assumption about the prior explains the premium and the curves?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    assert await store.personality.signals(["T-1", "T-2"]) == []
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome is None


async def test_run_detects_recorded_turns_from_the_bus(store, bus):
    record = turn("T-1", "C-1", 1_000.0, "I keep reading between conversations.",
                  speaker="assistant", was_interrupted=True, interrupted_at_fraction=0.5)
    await seed_turns(store, [record])
    task = asyncio.create_task(detector(store, bus).run())
    await asyncio.sleep(0)
    bus.publish(TurnRecorded(ts=record.created_ts, record=record))

    async def stored():
        return await store.personality.signals(["T-1"])

    await until(stored)
    task.cancel()
    assert [signal.signal for signal in await stored()] == ["interruption"]


async def test_cancelling_run_closes_the_subscription(store, bus):
    task = asyncio.create_task(detector(store, bus).run())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bus._subscriptions == []
