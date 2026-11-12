import asyncio
from collections.abc import AsyncIterator

from jarvis.contracts import AnswerUnit
from jarvis.turns.spoken_reply import SpokenReply
from tests.turns.fakes import EchoVoice, FakeSpeechOutput, VirtualClock, settle


def built() -> tuple[SpokenReply, FakeSpeechOutput, VirtualClock, list[str]]:
    """A spoken reply wired to a recording speech output on a virtual clock."""
    time = VirtualClock()
    speech_out = FakeSpeechOutput(time)
    heard: list[str] = []
    reply = SpokenReply(speech_out, EchoVoice(), lambda: None, heard.append, time.sleep)
    return reply, speech_out, time, heard


async def taken() -> bool:
    """Reports that the responder took a steer."""
    return True


async def stream(*texts: str, gate: asyncio.Event | None = None) -> AsyncIterator[AnswerUnit]:
    """Yields one answer unit per text, then waits for `gate` when one is given."""
    for text in texts:
        yield AnswerUnit(text=text)
    if gate is not None:
        await gate.wait()


async def steered_stream(gate: asyncio.Event) -> AsyncIterator[AnswerUnit]:
    """Yields a first answer, holds, then yields the steered answer."""
    yield AnswerUnit(text="One.")
    yield AnswerUnit(text="Dropped.")
    await gate.wait()
    yield AnswerUnit(text="Back.")


async def test_units_reach_speech_in_order():
    reply, speech_out, time, _ = built()
    reply.start(stream("One.", "Two."))
    task = asyncio.create_task(reply.speak())
    await time.advance(2.0)
    results = await task
    assert [result.text_spoken for result in results] == ["One. Two."]
    assert speech_out.said == [("answer", "One."), ("answer", "Two.")]


async def test_a_steer_drops_the_units_that_wait_and_reports_the_words_heard():
    gate = asyncio.Event()
    reply, speech_out, time, heard = built()
    reply.start(steered_stream(gate))
    task = asyncio.create_task(reply.speak())
    await settle()
    assert await reply.steer(taken(), "R-1") is True
    gate.set()
    await time.advance(2.0)
    await task
    assert speech_out.said == [("answer", "One."), ("answer", "Back.")]
    assert heard == ["One."]
    assert reply.steered == {"R-1": "spoke"}
    assert reply.repaired


async def test_a_steer_answered_with_nothing_is_silent():
    gate = asyncio.Event()
    reply, _, time, _ = built()
    reply.start(stream("One.", gate=gate))
    task = asyncio.create_task(reply.speak())
    await settle()
    assert await reply.steer(taken(), "R-1") is True
    gate.set()
    await time.advance(2.0)
    await task
    assert reply.steered == {"R-1": "silent"}
    assert not reply.repaired


async def test_two_steers_before_the_cut_share_one_segment():
    gate = asyncio.Event()
    reply, _, time, _ = built()
    reply.start(steered_stream(gate))
    task = asyncio.create_task(reply.speak())
    await settle()
    assert await reply.steer(taken(), "R-1") is True
    assert await reply.steer(taken(), "R-2") is True
    gate.set()
    await time.advance(2.0)
    await task
    assert reply.steered == {"R-1": "spoke", "R-2": "spoke"}


async def test_a_steer_that_never_speaks_is_cut():
    reply, _, _, _ = built()
    assert await reply.steer(taken(), "R-1") is True
    await reply.close()
    assert reply.steered == {"R-1": "cut"}


async def test_streaming_is_true_while_the_pump_runs():
    gate = asyncio.Event()
    reply, _, _, _ = built()
    reply.start(stream(gate=gate))
    assert reply.streaming
    gate.set()
    await settle()
    assert not reply.streaming
