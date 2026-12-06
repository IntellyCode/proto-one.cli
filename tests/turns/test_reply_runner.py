import asyncio

from jarvis.contracts import PlaybackCut
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import (
    FakeResponder,
    FakeSpeechOutput,
    RecordingBus,
    VirtualClock,
    settle,
)


def rig() -> tuple[ReplyRunner, TurnStateMachine, FakeSpeechOutput, FakeResponder]:
    time = VirtualClock()
    machine = TurnStateMachine(RecordingBus(), time.now(), lambda: None)
    speech_out, responder = FakeSpeechOutput(time), FakeResponder(time, "Ok.")
    runner = ReplyRunner(machine, speech_out, responder, time.now)
    return runner, machine, speech_out, responder


async def test_the_current_reply_returns_to_idle_when_it_finishes():
    runner, machine, *_ = rig()
    machine.enter("answer_speaking", 0.0)
    seen: list[bool] = []

    async def reply():
        me = asyncio.current_task()
        seen.append(runner.is_current(me))
        runner.finish(me)

    runner.start(reply())
    await settle()
    assert seen == [True]
    assert machine.state == "idle"


async def test_a_superseded_reply_leaves_the_state():
    runner, machine, *_ = rig()
    gate = asyncio.Event()

    async def reply():
        me = asyncio.current_task()
        await gate.wait()
        runner.finish(me)

    runner.start(reply())
    runner.start(gate.wait())
    machine.enter("answer_speaking", 0.0)
    gate.set()
    await settle()
    assert machine.state == "answer_speaking"


async def test_cut_drops_the_reply_and_silences_the_speaker():
    runner, machine, speech_out, responder = rig()
    machine.enter("answer_speaking", 0.0)
    seen: list[bool] = []
    gate = asyncio.Event()

    async def reply():
        me = asyncio.current_task()
        await gate.wait()
        seen.append(runner.is_current(me))
        runner.finish(me)

    runner.start(reply())
    await runner.cut()
    gate.set()
    await settle()
    assert seen == [False]
    assert machine.state == "answer_speaking"
    assert (speech_out.stops, responder.interrupts) == (1, 1)


def cut_of(prefix: str) -> PlaybackCut:
    return PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="One two three four.",
        fraction_played=0.5,
        spoken_prefix=prefix,
        speech_id="S2",
        speech_prefix=prefix,
    )


async def test_a_cut_hands_the_responder_the_words_that_played():
    runner, _, speech_out, responder = rig()
    speech_out.stop = lambda: cut_of("One two")
    await runner.cut()
    speech_out.stop = lambda: None
    await runner.cut()
    assert responder.played == ["One two", ""]
    assert [cut and cut.speech_id for cut in responder.cuts] == ["S2", None]


async def test_yielding_the_floor_hands_the_responder_the_words_that_played():
    runner, _, speech_out, responder = rig()
    speech_out.stop = lambda: cut_of("One two")
    await runner.yield_floor()
    speech_out.stop = lambda: None
    await runner.yield_floor()
    assert responder.played == ["One two", ""]
    assert [cut and cut.speech_id for cut in responder.cuts] == ["S2", None]
    assert (responder.yields, responder.interrupts) == (2, 0)
