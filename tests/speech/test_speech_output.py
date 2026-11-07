import asyncio
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable

import numpy as np
import pytest

from jarvis.config.bridge_config import BridgeConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import PlaybackCut, SpeechOutputPort
from jarvis.speech import SpeechOutput, speech_output
from jarvis.speech.audio_player import AudioPlayer
from jarvis.speech.clip_bank import PHRASES
from tests.speech.fakes import CHUNK, FakeEngine, FakeStream, deltas, pull, recording_factory

TTS = TtsConfig(
    engine="pocket",
    voice="alba",
    output_device=None,
    blocksize=CHUNK,
    clause_min_words=6,
    clause_deadline_ms=500,
    frames_after_eos=2,
)

Rig = tuple[SpeechOutput, FakeEngine, FakeStream]


def bridge(clip_bank: bool) -> BridgeConfig:
    return BridgeConfig(
        enabled=True,
        min_words=4,
        restart_every_s=2.0,
        cover_slack=2,
        take_deadline_s=1.0,
        max_words=12,
        social_max_words=15,
        recycle_after=25,
        clip_bank=clip_bank,
    )


@pytest.fixture
async def speech(monkeypatch) -> AsyncIterator[Callable[[bool], Awaitable[Rig]]]:
    engines: list[FakeEngine] = []
    streams: list[FakeStream] = []
    outputs: list[SpeechOutput] = []

    def engine(voice: str, frames_after_eos: int | None) -> FakeEngine:
        engines.append(FakeEngine(voice, frames_after_eos))
        return engines[-1]

    def player(device: str | int | None, blocksize: int) -> AudioPlayer:
        return AudioPlayer(device, blocksize, recording_factory(streams))

    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": engine})
    monkeypatch.setattr(speech_output, "AudioPlayer", player)

    async def start(clip_bank: bool) -> Rig:
        output = SpeechOutput(TTS, bridge(clip_bank))
        await output.start()
        outputs.append(output)
        return output, engines[-1], streams[-1]

    yield start
    for output in outputs:
        await output.close()


async def pump(stream: FakeStream) -> None:
    while True:
        pull(stream, CHUNK)
        await asyncio.sleep(0)


async def until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 2.0
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.001)


async def test_say_returns_spoken_text_and_first_audio_ts(speech):
    output, engine, stream = await speech(False)
    port: SpeechOutputPort = output
    pumping = asyncio.create_task(pump(stream))
    t0 = time.time()
    result = await asyncio.wait_for(
        port.say(deltas("Hello there. How", " are **you**?"), "answer", "U-1"), 2.0
    )
    pumping.cancel()
    assert engine.texts == ["Hello there.", "How are you?"]
    assert result.utterance_id == "U-1"
    assert result.text_spoken == "Hello there. How are you?"
    assert result.first_audio_ts is not None
    assert t0 <= result.first_audio_ts <= result.finished_ts
    assert not result.was_stopped
    assert result.cut is None
    assert all(name.startswith("tts") for name in engine.threads)


async def test_engine_receives_voice_and_frames_after_eos(speech):
    _, engine, _ = await speech(False)
    assert (engine.voice, engine.frames_after_eos) == ("alba", 2)


async def test_humour_tag_is_spoken_and_returned_without_the_tag(speech):
    output, engine, stream = await speech(False)
    pumping = asyncio.create_task(pump(stream))
    reply = deltas("That costs ⟨h:deadpan_", "number⟩ exactly 4.2 billion. Roughly.")
    result = await asyncio.wait_for(output.say(reply, "answer", "U-1"), 2.0)
    pumping.cancel()
    assert engine.texts == ["That costs exactly 4.2 billion.", "Roughly."]
    assert result.text_spoken == "That costs exactly 4.2 billion. Roughly."


async def test_stop_returns_cut_with_played_clauses_and_played_words(speech):
    output, engine, stream = await speech(False)
    text = "One two three four. Five six seven eight."
    say = asyncio.create_task(output.say(deltas(text), "answer", "U-1"))
    await until(lambda: engine.finished == 2)
    for _ in range(6):
        pull(stream, CHUNK)
    assert output.is_playing()
    assert output.current_clause_text() == "Five six seven eight."
    cut = output.stop()
    assert cut == PlaybackCut(
        utterance_id="U-1",
        clause_text="Five six seven eight.",
        fraction_played=0.5,
        spoken_prefix="One two three four. Five six",
    )
    result = await asyncio.wait_for(say, 1.0)
    assert result.was_stopped
    assert result.cut == cut
    assert result.text_spoken == "One two three four. Five six"
    assert all(stop.is_set() for stop in engine.stops)
    assert not output.is_playing()
    assert output.current_clause_text() is None
    assert np.all(pull(stream, CHUNK) == 0.0)


async def test_stop_during_bridge_cuts_bridge_and_answer_reports_nothing_spoken(speech):
    output, engine, stream = await speech(False)
    bridge_say = asyncio.create_task(output.say(deltas("Right, one moment."), "bridge", "B-1"))
    answer_say = asyncio.create_task(output.say(deltas("The answer is four."), "answer", "A-1"))
    await until(lambda: engine.finished == 2)
    pull(stream, CHUNK)
    cut = output.stop()
    assert cut is not None
    assert cut.utterance_id == "B-1"
    bridge_result, answer_result = await asyncio.wait_for(
        asyncio.gather(bridge_say, answer_say), 1.0
    )
    assert bridge_result.cut == cut
    assert answer_result.was_stopped
    assert answer_result.text_spoken == ""
    assert answer_result.cut is None
    assert answer_result.first_audio_ts is None


async def test_clip_bank_renders_only_when_enabled(speech):
    _, engine, _ = await speech(False)
    assert engine.texts == []
    _, engine, _ = await speech(True)
    assert engine.texts == PHRASES


def tts_threads() -> list[str]:
    return [thread.name for thread in threading.enumerate() if thread.name.startswith("tts")]


async def test_close_twice_ends_the_tts_thread_and_closes_the_stream(speech):
    output, _, stream = await speech(True)
    assert tts_threads()
    await output.close()
    await output.close()
    assert stream.closed
    assert tts_threads() == []


async def test_close_before_start_finishes(monkeypatch):
    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": FakeEngine})
    output = SpeechOutput(TTS, bridge(False))
    await output.close()
    await output.close()
    assert tts_threads() == []


async def test_play_clip_plays_the_named_clip(speech):
    output, _, stream = await speech(True)
    pumping = asyncio.create_task(pump(stream))
    result = await asyncio.wait_for(output.play_clip("Hmm.", "B-2"), 2.0)
    pumping.cancel()
    assert result.text_spoken == "Hmm."
    assert result.first_audio_ts is not None
    assert not result.was_stopped
