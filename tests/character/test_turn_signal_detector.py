import asyncio

from jarvis.character.turn_signal_detector import TurnSignalDetector
from jarvis.contracts import TurnRecorded
from tests.character.samples import seed_turns, turn
from tests.fakes.fake_embedder import FakeEmbedder
from tests.sleep.samples import until


def detector(store, bus, config) -> TurnSignalDetector:
    return TurnSignalDetector(
        bus, store.turns, store.personality, FakeEmbedder(), config.character
    )


async def test_text_cues_become_signals(store, bus, config):
    turns = [
        turn("T-1", "C-1", 1_000.0, "Risk has known odds.", speaker="assistant"),
        turn("T-2", "C-1", 1_010.0, "Come again? Are you sure?", speaker="user"),
        turn("T-3", "C-1", 1_020.0, "Yes, Knight's definition.", speaker="assistant"),
        turn("T-4", "C-1", 1_030.0, "Perfect, thanks.", speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus, config)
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


async def test_interrupted_assistant_turn_and_engaged_followup(store, bus, config):
    answer = "One assumption about the second order prior explains the premium and the curves."
    turns = [
        turn("T-1", "C-1", 1_000.0, answer, speaker="assistant", was_interrupted=True,
             interrupted_at_fraction=0.5),
        turn("T-2", "C-1", 1_010.0, "So one assumption about the prior explains the premium?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    [interruption] = await store.personality.signals(["T-1"])
    assert interruption.signal == "interruption"
    [engaged] = await store.personality.signals(["T-2"])
    assert engaged.signal == "engaged_followup"
    assert engaged.detector == "embedding"
    assert engaged.confidence >= 0.6


async def test_laughter_lands_a_humour_attempt_and_a_repair_misses_one(store, bus, config):
    turns = [
        turn("T-1", "C-1", 1_000.0, "The premium is 0.3 basis points, about one coffee.",
             speaker="assistant", humour_types=["deadpan_number"]),
        turn("T-2", "C-1", 1_010.0, "Haha, good one.", speaker="user"),
        turn("T-3", "C-1", 1_020.0, "The referee wanted an appendix longer than the paper.",
             speaker="assistant", humour_types=["understatement"]),
        turn("T-4", "C-1", 1_030.0, "Sorry? Say that again.", speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    [laugh] = await store.personality.signals(["T-2"])
    assert (laugh.signal, laugh.confidence) == ("laughter", 0.5)
    [landed] = await store.personality.attempts(["T-1"])
    [missed] = await store.personality.attempts(["T-3"])
    assert landed.outcome == "landed"
    assert missed.outcome == "missed"


async def test_an_amusement_phrase_from_config_lands_an_attempt(store, bus, config):
    turns = [
        turn("T-1", "C-1", 1_000.0, "The appendix is longer than the paper.",
             speaker="assistant", humour_types=["understatement"]),
        turn("T-2", "C-1", 1_010.0, "Nice one.", speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    [laugh] = [
        signal for signal in await store.personality.signals(["T-2"])
        if signal.signal == "laughter"
    ]
    assert (laugh.signal, laugh.confidence) == ("laughter", 0.5)
    [landed] = await store.personality.attempts(["T-1"])
    assert landed.outcome == "landed"


async def test_playing_along_without_laughter_is_engaged_and_stays_neutral(store, bus, config):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "One assumption about the second order prior explains the premium and the curves.",
             speaker="assistant", humour_types=["deadpan_number"]),
        turn("T-2", "C-1", 1_010.0,
             "So one assumption about the prior explains the premium and the curves?",
             speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    [engaged] = await store.personality.signals(["T-2"])
    assert engaged.signal == "engaged_followup"
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_a_serious_question_after_a_joke_stays_neutral(store, bus, config):
    turns = [
        turn("T-1", "C-1", 1_000.0,
             "One assumption about the second order prior explains the premium and the curves.",
             speaker="assistant", humour_types=["deadpan_number"]),
        turn("T-2", "C-1", 1_010.0,
             "What does the assumption about the second order prior mean for the premium and the "
             "curves?", speaker="user"),
    ]
    await seed_turns(store, turns)
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    assert "engaged_followup" in {
        signal.signal for signal in await store.personality.signals(["T-2"])
    }
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_an_interruption_inside_the_joke_clause_misses(store, bus, config):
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
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    [missed] = await store.personality.attempts(["T-1"])
    assert missed.outcome == "missed"


async def test_an_interruption_after_the_joke_clause_is_neutral(store, bus, config):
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
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_an_interruption_at_the_joke_clause_boundary_is_neutral(store, bus, config):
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
    signals = detector(store, bus, config)
    for record in turns:
        await signals.detect(record)
    [attempt] = await store.personality.attempts(["T-1"])
    assert attempt.outcome == "neutral"


async def test_a_repeated_laugh_is_laughter(store, bus, config):
    turns = [turn("T-1", "C-1", 1_000.0, "hahaha", speaker="user")]
    await seed_turns(store, turns)
    await detector(store, bus, config).detect(turns[0])
    [laugh] = await store.personality.signals(["T-1"])
    assert (laugh.signal, laugh.confidence) == ("laughter", 0.5)


async def test_an_empty_phrase_list_matches_no_turn(store, bus, config):
    quiet = config.model_copy(
        update={"character": config.character.model_copy(update={"amusement_phrases": []})}
    )
    turns = [turn("T-1", "C-1", 1_000.0, "hahaha", speaker="user")]
    await seed_turns(store, turns)
    await detector(store, bus, quiet).detect(turns[0])
    assert await store.personality.signals(["T-1"]) == []


async def test_run_detects_recorded_turns_from_the_bus(store, bus, config):
    record = turn("T-1", "C-1", 1_000.0, "Thanks, that was great.", speaker="user")
    await seed_turns(store, [record])
    task = asyncio.create_task(detector(store, bus, config).run())
    await asyncio.sleep(0)
    bus.publish(TurnRecorded(ts=record.created_ts, record=record))

    async def stored():
        return await store.personality.signals(["T-1"])

    await until(stored)
    task.cancel()
    assert [signal.signal for signal in await stored()] == ["praise"]
