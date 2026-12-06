import asyncio
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest

from jarvis.brain.sentences import Sentences
from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import PlaybackCut, SpeechOutputPort, SpokenClause
from jarvis.signals.reply_reader import ReplyReader
from jarvis.speech.text_speech_output import TextSpeechOutput
from tests.speech.fakes import RecordingBus
from tests.turns.fakes import drain

TTS = TtsConfig(
    engine="pocket",
    voice="alba",
    output_device=None,
    blocksize=480,
    frames_after_eos=2,
    pocket_volume_db=0.0,
    qwen_volume_db=0.0,
    qwen_size="small",
    qwen_small_model=Path("models/qwen"),
    qwen_large_model=Path("models/qwen-large"),
    voices_dir=Path("config/voices"),
    qwen_voice="jarvis",
    qwen_streaming_interval_s=0.32,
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


async def test_keep_keeps_no_clip():
    output = TextSpeechOutput(lambda line: None, TTS, RecordingBus())
    assert await output.keep("On it.") is None


async def test_say_shows_each_clause_and_writes_the_reply_once():
    written: list[str] = []
    bus = RecordingBus()
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS, bus)
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    queue.put_nowait(spoken("Hello there."))
    await until(lambda: port.current_clause_text() == "Hello there.")
    assert written == []
    assert bus.edges() == [True]
    assert port.is_playing()
    assert port.current_clause_text() == "Hello there."
    queue.put_nowait(spoken("How are you?"))
    queue.put_nowait(None)
    result = await asyncio.wait_for(say, 1.0)
    assert written == ["Hello there. How are you?"]
    assert result.utterance_id == "U-1"
    assert result.text_spoken == "Hello there. How are you?"
    assert result.first_audio_ts is None
    assert not result.was_stopped
    assert result.cut is None
    assert not port.is_playing()
    assert bus.edges() == [True, False]
    assert {event.utterance_id for event in bus.events} == {"U-1"}


async def test_a_multi_line_draft_is_written_as_the_model_wrote_it():
    written: list[str] = []
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS, RecordingBus())
    draft = "Subject: Garden chairs\nHi Morgan,\nCan the chairs ship?\nBest,\nDenis"
    sentences = Sentences()
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    for unit in [*sentences.feed(draft), *sentences.flush()]:
        text = ReplyReader().read(unit).text
        queue.put_nowait(SpokenClause(text=text, lane="answer", written=unit))
    queue.put_nowait(None)
    result = await asyncio.wait_for(port.say(queued(queue), "U-1"), 1.0)
    assert written == [draft]
    assert result.text_spoken == draft


async def test_stop_ends_writing_after_the_current_clause():
    written: list[str] = []
    bus = RecordingBus()
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS, bus)
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    queue.put_nowait(spoken("First clause here."))
    await until(lambda: port.current_clause_text() == "First clause here.")
    cut = port.stop()
    assert cut == PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="First clause here.",
        fraction_played=1.0,
        spoken_prefix="First clause here.",
    )
    result = await asyncio.wait_for(say, 1.0)
    assert written == ["First clause here."]
    assert result.was_stopped
    assert result.cut == cut
    assert result.text_spoken == "First clause here."
    queue.put_nowait(spoken("Second clause here."))
    queue.put_nowait(None)
    await until(queue.empty)
    await drain()
    assert written == ["First clause here."]
    assert bus.edges() == [True, False]
    assert not port.is_playing()
    assert port.current_clause_text() is None
    assert port.stop() is None


async def test_a_written_reply_has_no_progress():
    written: list[str] = []
    bus = RecordingBus()
    port: SpeechOutputPort = TextSpeechOutput(written.append, TTS, bus)
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    queue.put_nowait(spoken("Hello there."))
    await until(lambda: port.current_clause_text() == "Hello there.")
    assert port.current_clause_progress() is None
    queue.put_nowait(None)
    await asyncio.wait_for(say, 1.0)
    assert port.current_clause_progress() is None


async def test_audio_started_reads_whether_a_reply_is_being_written():
    port = TextSpeechOutput([].append, TTS, RecordingBus())
    assert not port.audio_started()
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    queue.put_nowait(spoken("Hello there."))
    await until(port.audio_started)
    queue.put_nowait(None)
    await asyncio.wait_for(say, 1.0)
    assert not port.audio_started()


async def test_a_cancelled_say_closes_the_reply():
    port: SpeechOutputPort = TextSpeechOutput([].append, TTS, RecordingBus())
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    queue.put_nowait(spoken("Hello there."))
    await until(port.audio_started)
    say.cancel()
    with pytest.raises(asyncio.CancelledError):
        await say
    assert not port.speaking()
    assert port.current_clause_text() is None
    queue.put_nowait(None)
    await until(queue.empty)
    await drain()


def line(text: str, speech_id: str) -> SpokenClause:
    return SpokenClause(text=text, lane="answer", speech_id=speech_id)


async def test_the_result_lists_the_speak_calls_written_whole():
    port: SpeechOutputPort = TextSpeechOutput([].append, TTS, RecordingBus())
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    for clause in (line("One.", "S1"), line("Two.", "S1"), line("Three.", "S2")):
        queue.put_nowait(clause)
    queue.put_nowait(None)
    result = await asyncio.wait_for(say, 1.0)
    assert result.played_ids == ["S1", "S2"]


async def test_a_stop_cuts_the_speak_call_of_the_last_written_clause():
    port: SpeechOutputPort = TextSpeechOutput([].append, TTS, RecordingBus())
    queue: asyncio.Queue[SpokenClause | None] = asyncio.Queue()
    say = asyncio.create_task(port.say(queued(queue), "U-1"))
    for clause in (line("One.", "S1"), line("Two.", "S2"), line("Three.", "S2")):
        queue.put_nowait(clause)
    await until(lambda: port.current_clause_text() == "Three.")
    cut = port.stop()
    assert cut is not None
    assert (cut.speech_id, cut.speech_prefix) == ("S2", "Two. Three.")
    result = await asyncio.wait_for(say, 1.0)
    assert result.played_ids == ["S1"]


def test_unplayed_s_is_zero_for_a_written_reply():
    assert TextSpeechOutput([].append, TTS, RecordingBus()).unplayed_s() == 0.0
