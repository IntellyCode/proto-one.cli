import asyncio
import time
from collections.abc import AsyncIterator, Callable

from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import PlaybackCut, SpeechOutputPort
from jarvis.speech.text_speech_output import TextSpeechOutput

TTS = TtsConfig(
    engine="pocket",
    voice="alba",
    output_device=None,
    blocksize=480,
    clause_min_words=6,
    clause_deadline_ms=500,
    frames_after_eos=2,
)


async def queued(queue: asyncio.Queue[str | None]) -> AsyncIterator[str]:
    while (delta := await queue.get()) is not None:
        yield delta


async def until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 2.0
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.001)


async def test_say_writes_each_clause_as_it_closes():
    written: list[str] = []
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS)
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "answer", "U-1"))
    queue.put_nowait("Hello there. How")
    await until(lambda: written == ["Hello there."])
    assert port.is_playing()
    assert port.current_clause_text() == "Hello there."
    queue.put_nowait(" are **you**?")
    queue.put_nowait(None)
    result = await asyncio.wait_for(say, 1.0)
    assert written == ["Hello there.", "How are you?"]
    assert result.utterance_id == "U-1"
    assert result.text_spoken == "Hello there. How are you?"
    assert result.first_audio_ts is None
    assert not result.was_stopped
    assert result.cut is None
    assert not port.is_playing()


async def test_stop_ends_writing_after_the_current_clause():
    written: list[str] = []
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS)
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "answer", "U-1"))
    queue.put_nowait("First clause here. Second")
    await until(lambda: written == ["First clause here."])
    cut = port.stop()
    assert cut == PlaybackCut(
        utterance_id="U-1",
        clause_text="First clause here.",
        fraction_played=1.0,
        spoken_prefix="First clause here.",
    )
    result = await asyncio.wait_for(say, 1.0)
    assert result.was_stopped
    assert result.cut == cut
    assert result.text_spoken == "First clause here."
    queue.put_nowait(" part. Third one.")
    queue.put_nowait(None)
    await until(queue.empty)
    await asyncio.sleep(0.01)
    assert written == ["First clause here."]
    assert not port.is_playing()
    assert port.current_clause_text() is None
    assert port.stop() is None


async def test_play_clip_writes_the_phrase():
    written: list[str] = []
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS)
    result = await port.play_clip("Hmm.", "U-2")
    assert written == ["Hmm."]
    assert result.text_spoken == "Hmm."
