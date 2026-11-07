import asyncio

from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import (
    FakeBridge,
    FakeResponder,
    FakeSpeechOutput,
    RecordingBus,
    VirtualClock,
    settle,
)


def rig() -> tuple[ReplyRunner, TurnStateMachine, FakeSpeechOutput, FakeResponder, FakeBridge]:
    time = VirtualClock()
    machine = TurnStateMachine(RecordingBus(), time.now(), lambda: None)
    speech_out, responder, bridge = FakeSpeechOutput(time), FakeResponder(time, "Ok."), FakeBridge()
    runner = ReplyRunner(machine, speech_out, responder, bridge, time.now)
    return runner, machine, speech_out, responder, bridge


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


async def test_cut_drops_the_reply_and_silences_every_lane():
    runner, machine, speech_out, responder, bridge = rig()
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
    assert (speech_out.stops, responder.interrupts, bridge.cancels) == (1, 1, 1)
