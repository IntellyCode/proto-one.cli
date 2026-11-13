import asyncio
from collections.abc import AsyncIterator

from jarvis.contracts import AnswerUnit
from jarvis.turns.spoken_reply import SpokenReply
from jarvis.turns.word_cut import WordCut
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


async def test_text_then_a_tool_then_no_text_speaks_once_and_records_a_spoken_turn():
    gate = asyncio.Event()
    reply, speech_out, time, _ = built()
    reply.start(stream("I'll remember that.", gate=gate))
    task = asyncio.create_task(reply.speak())
    await settle()
    gate.set()
    await time.advance(2.0)
    results = await task
    assert speech_out.said == [("answer", "I'll remember that.")]
    assert [result.text_spoken for result in results] == ["I'll remember that."]
    assert reply.said is True
    assert reply.text == "I'll remember that."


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


async def test_a_steer_with_a_word_cut_stops_at_the_word_and_speaks_the_steer():
    gate = asyncio.Event()
    reply, speech_out, time, heard = built()
    reply.start(steered_stream(gate))
    task = asyncio.create_task(reply.speak())
    await settle()
    word = WordCut(speech_out, time.sleep)
    speech_out.progress = [("One.", 0.5), ("One.", 1.0)]
    word.point()
    assert await reply.steer(taken(), "R-1", word) is True
    gate.set()
    await time.advance(2.0)
    await task
    assert speech_out.stops == 1
    assert speech_out.said[-1] == ("answer", "Back.")
    assert reply.steered == {"R-1": "spoke"}
    assert len(heard) == 1


async def test_a_steered_segment_is_recorded_as_its_own_cut():
    gate = asyncio.Event()
    reply, speech_out, time, _ = built()
    reply.start(steered_stream(gate))
    task = asyncio.create_task(reply.speak())
    await settle()
    word = WordCut(speech_out, time.sleep)
    speech_out.progress = [("One.", 0.5), ("One.", 1.0)]
    word.point()
    assert await reply.steer(taken(), "R-1", word) is True
    gate.set()
    await time.advance(2.0)
    results = await task
    assert results[0].was_stopped is False
    assert results[0].cut is not None
