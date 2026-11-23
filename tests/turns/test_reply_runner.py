import asyncio
import threading
from collections.abc import Awaitable, Callable

from jarvis.contracts import Injection, PlaybackCut
from jarvis.speech import SpeechOutput, speech_output
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.speech.fakes import CHUNK, FakeEngine, FakeStream, pull, recording_factory
from tests.speech.test_speech_output import TTS, clauses, holding, sealed, spoken, until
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


async def test_cut_at_word_stops_an_utterance_between_its_clauses(monkeypatch):
    engine = FakeEngine("alba", 2)
    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": lambda config: engine})
    streams: list[FakeStream] = []
    output = SpeechOutput(TTS, RecordingBus(), recording_factory(streams))
    await output.start()
    stream = streams[0]
    time = VirtualClock()
    machine = TurnStateMachine(RecordingBus(), time.now(), lambda: None)
    runner = ReplyRunner(machine, output, FakeResponder(time, "Ok."), time.now)
    gate = threading.Event()
    holding(engine, "World again", gate, 0)
    say = asyncio.create_task(
        output.say(
            clauses(spoken("Hello there", "answer"), spoken("World again", "answer")), "U-1"
        )
    )
    try:
        await until(lambda: sealed(output, "U-1-0") and len(output._texts["U-1"]) == 2)
        pull(stream, 2 * CHUNK + 10)
        assert not output.is_playing()
        assert output.speaking()
        cut = await runner.cut_at_word(runner.word_cut())
        assert cut is not None
        assert cut.clause_index == 1
        assert cut.spoken_prefix == "Hello there"
        assert cut.heard_words == ""
        result = await asyncio.wait_for(say, 2.0)
        assert result.text_spoken == "Hello there"
        assert result.was_stopped
        assert result.cut == cut
    finally:
        gate.set()
        await until(lambda: not output._feeds)
        await output.close()


async def test_speaking_reads_whether_an_utterance_is_open():
    runner, _, speech_out, _ = rig()
    assert runner.speaking() is False
    speech_out._texts["U-1"] = []
    assert runner.speaking() is True
    assert speech_out.is_playing() is False


def cut_of(prefix: str) -> PlaybackCut:
    return PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="One two three four.",
        fraction_played=0.5,
        spoken_prefix=prefix,
    )


async def test_a_cut_hands_the_responder_the_words_that_played():
    runner, _, speech_out, responder = rig()
    speech_out.stop = lambda: cut_of("One two")
    await runner.cut()
    speech_out.stop = lambda: None
    await runner.cut()
    assert responder.played == ["One two", ""]


async def test_yielding_the_floor_hands_the_responder_the_words_that_played():
    runner, _, speech_out, responder = rig()
    speech_out.stop = lambda: cut_of("One two")
    await runner.yield_floor()
    speech_out.stop = lambda: None
    await runner.yield_floor()
    assert responder.played == ["One two", ""]
    assert (responder.yields, responder.interrupts) == (2, 0)
