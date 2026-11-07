import asyncio

from jarvis.character.turn_signal_detector import TurnSignalDetector
from jarvis.contracts import TurnRecorded
from tests.character.samples import seed_turns, turn
from tests.fakes.fake_embedder import FakeEmbedder
from tests.sleep.samples import until


def detector(store, bus) -> TurnSignalDetector:
    return TurnSignalDetector(bus, store.turns, store.personality, FakeEmbedder())


async def test_text_cues_become_signals(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0, "Risk has known odds.", speaker="assistant"),
        turn("T-2", "C-1", 1_010.0, "Come again? Are you sure?", speaker="user"),
        turn("T-3", "C-1", 1_020.0, "Yes, Knight's definition.", speaker="assistant"),
        turn("T-4", "C-1", 1_030.0, "Perfect, thanks.", speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    found = {(s.turn_id, s.signal, s.confidence) for s in await store.personality.signals(
        ["T-2", "T-4"]
    )}
    assert found == {
        ("T-2", "repair_request", 1.0),
        ("T-2", "challenge", 1.0),
        ("T-4", "praise", 1.0),
    }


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


async def test_laughter_lands_a_humour_attempt_and_a_repair_misses_one(store, bus):
    turns = [
        turn("T-1", "C-1", 1_000.0, "The premium is 0.3 basis points, about one coffee.",
             speaker="assistant", humour_types=["deadpan_number"]),
        turn("T-2", "C-1", 1_010.0, "Haha, good one.", speaker="user"),
        turn("T-3", "C-1", 1_020.0, "The referee wanted an appendix longer than the paper.",
             speaker="assistant", humour_types=["understatement"]),
        turn("T-4", "C-1", 1_030.0, "Sorry? Say that again.", speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus)
    for record in turns:
        await signals.detect(record)
    [laugh] = await store.personality.signals(["T-2"])
    assert (laugh.signal, laugh.confidence) == ("laughter", 0.5)
    [landed] = await store.personality.attempts(["T-1"])
    [missed] = await store.personality.attempts(["T-3"])
    assert landed.outcome == "landed"
    assert missed.outcome == "missed"


async def test_run_detects_recorded_turns_from_the_bus(store, bus):
    record = turn("T-1", "C-1", 1_000.0, "Thanks, that was great.", speaker="user")
    await seed_turns(store, [record])
    task = asyncio.create_task(detector(store, bus).run())
    await asyncio.sleep(0)
    bus.publish(TurnRecorded(ts=record.created_ts, record=record))

    async def stored():
        return await store.personality.signals(["T-1"])

    await until(stored)
    task.cancel()
    assert [signal.signal for signal in await stored()] == ["praise"]
