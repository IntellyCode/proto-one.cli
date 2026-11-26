import asyncio
from collections.abc import AsyncIterator

from jarvis.contracts import AnswerUnit
from jarvis.turns.spoken_reply import SpokenReply
from tests.turns.fakes import EchoVoice, FakeSpeechOutput, VirtualClock, settle


def built() -> tuple[SpokenReply, FakeSpeechOutput, VirtualClock]:
    """A spoken reply wired to a recording speech output on a virtual clock."""
    time = VirtualClock()
    speech_out = FakeSpeechOutput(time)
    return SpokenReply(speech_out, EchoVoice()), speech_out, time


async def stream(*texts: str, gate: asyncio.Event | None = None) -> AsyncIterator[AnswerUnit]:
    """Yields one answer unit per text, then waits for `gate` when one is given."""
    for text in texts:
        yield AnswerUnit(text=text)
    if gate is not None:
        await gate.wait()


async def failing() -> AsyncIterator[AnswerUnit]:
    """Yields one answer unit, then raises."""
    yield AnswerUnit(text="One.")
    raise RuntimeError("stream broke")


async def test_units_reach_speech_in_order():
    reply, speech_out, time = built()
    reply.start(stream("One.", "Two."))
    task = asyncio.create_task(reply.speak())
    await time.advance(2.0)
    results = await task
    assert [result.text_spoken for result in results] == ["One. Two."]
    assert speech_out.said == [("answer", "One."), ("answer", "Two.")]


async def test_text_then_a_tool_then_no_text_speaks_once_and_records_a_spoken_turn():
    gate = asyncio.Event()
    reply, speech_out, time = built()
    reply.start(stream("I'll remember that.", gate=gate))
    task = asyncio.create_task(reply.speak())
    await settle()
    assert reply.streaming is True
    gate.set()
    await time.advance(2.0)
    results = await task
    assert speech_out.said == [("answer", "I'll remember that.")]
    assert [result.text_spoken for result in results] == ["I'll remember that."]
    assert reply.said is True
    assert reply.text == "I'll remember that."
    assert reply.streaming is False


async def test_a_failed_stream_speaks_what_came_and_records_the_failure():
    reply, speech_out, time = built()
    reply.start(failing())
    task = asyncio.create_task(reply.speak())
    await time.advance(2.0)
    await task
    await reply.close()
    assert speech_out.said == [("answer", "One.")]
    assert reply.failed is True
    assert reply.connection is False
