import asyncio
from collections.abc import Awaitable, Callable

from jarvis.contracts import Injection
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import (
    FakeResponder,
    FakeSpeechOutput,
    RecordingBus,
    VirtualClock,
    settle,
)


def rig(
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> tuple[ReplyRunner, TurnStateMachine, FakeSpeechOutput, FakeResponder]:
    time = VirtualClock()
    machine = TurnStateMachine(RecordingBus(), time.now(), lambda: None)
    speech_out, responder = FakeSpeechOutput(time), FakeResponder(time, "Ok.")
    runner = ReplyRunner(machine, speech_out, responder, time.now, sleep or asyncio.sleep)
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


async def test_a_reply_is_current_from_its_first_step_under_an_eager_task_factory():
    runner, machine, *_ = rig()
    machine.enter("answer_speaking", 0.0)
    seen: list[bool] = []

    async def reply():
        me = asyncio.current_task()
        seen.append(runner.is_current(me))
        runner.finish(me)

    loop = asyncio.get_running_loop()
    loop.set_task_factory(asyncio.eager_task_factory)
    try:
        runner.start(reply())
        await settle()
    finally:
        loop.set_task_factory(None)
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


async def test_cut_returns_when_the_responder_raises():
    runner, machine, speech_out, responder = rig()
    machine.enter("answer_speaking", 0.0)

    async def broken_interrupt():
        raise RuntimeError("responder broke")

    responder.interrupt = broken_interrupt
    await runner.cut()
    assert speech_out.stops == 1
    assert runner._task is None
    assert machine.state == "answer_speaking"


async def test_cut_at_word_returns_none_when_nothing_plays():
    runner, _, speech_out, _ = rig()
    assert await runner.cut_at_word(runner.word_cut()) is None
    assert speech_out.stops == 0


async def test_steer_hands_the_word_cut_to_the_reply():
    runner, _, _, responder = rig()
    responder.generating = True
    seen: list[object] = []

    class FakeReply:
        async def steer(self, steering, thought_id, word=None):
            taken = await steering
            seen.append(word)
            return taken

    reply = FakeReply()
    runner._reply = reply
    word = runner.word_cut()
    injection = Injection(kind="second_thought", lines=["[Second thought]"], source_ref="R-1")
    assert await runner.steer(injection, word) is True
    assert seen == [word]
