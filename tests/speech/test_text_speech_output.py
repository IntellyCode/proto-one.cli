import asyncio
import time
from collections.abc import AsyncIterator, Callable

from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import PlaybackCut, SpeechOutputPort, SpokenClause
from jarvis.speech.text_speech_output import TextSpeechOutput
from tests.speech.fakes import RecordingBus

TTS = TtsConfig(
    engine="pocket",
    voice="alba",
    output_device=None,
    blocksize=480,
    frames_after_eos=2,
)


async def queued(queue: asyncio.Queue[SpokenClause | None]) -> AsyncIterator[SpokenClause]:
    while (clause := await queue.get()) is not None:
        yield clause


def spoken(text: str, lane: str = "answer") -> SpokenClause:
    return SpokenClause(text=text, lane=lane)


async def until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10.0
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.001)


async def test_say_writes_each_clause():
    written: list[str] = []
    bus = RecordingBus()
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS, bus)
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    queue.put_nowait(spoken("Hello there."))
    await until(lambda: written == ["Hello there."])
    assert bus.edges() == [True]
    assert port.is_playing()
    assert port.current_clause_text() == "Hello there."
    queue.put_nowait(spoken("How are you?"))
    queue.put_nowait(None)
    result = await asyncio.wait_for(say, 1.0)
    assert written == ["Hello there.", "How are you?"]
    assert result.utterance_id == "U-1"
    assert result.text_spoken == "Hello there. How are you?"
    assert result.first_audio_ts is None
    assert not result.was_stopped
    assert result.cut is None
    assert not port.is_playing()
    assert bus.edges() == [True, False]
    assert {event.utterance_id for event in bus.events} == {"U-1"}


async def test_stop_ends_writing_after_the_current_clause():
    written: list[str] = []
    bus = RecordingBus()
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS, bus)
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    queue.put_nowait(spoken("First clause here."))
    await until(lambda: written == ["First clause here."])
    cut = port.stop()
    assert cut == PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="First clause here.",
        fraction_played=1.0,
        spoken_prefix="First clause here.",
    )
    result = await asyncio.wait_for(say, 1.0)
    assert result.was_stopped
    assert result.cut == cut
    assert result.text_spoken == "First clause here."
    queue.put_nowait(spoken("Second clause here."))
    queue.put_nowait(None)
    await until(queue.empty)
    await asyncio.sleep(0.01)
    assert written == ["First clause here."]
    assert bus.edges() == [True, False]
    assert not port.is_playing()
    assert port.current_clause_text() is None
    assert port.stop() is None
