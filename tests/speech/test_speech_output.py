import asyncio
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import numpy as np
import pytest

from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import (
    Lane,
    PlaybackCut,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
)
from jarvis.speech import SpeechOutput, speech_output
from jarvis.speech.audio_player import AudioPlayer
from tests.speech.fakes import (
    CHUNK,
    SINE,
    FakeEngine,
    FakeStream,
    RecordingBus,
    pull,
    recording_factory,
)

TTS = TtsConfig(
    engine="pocket",
    voice="alba",
    output_device=None,
    blocksize=CHUNK,
    frames_after_eos=2,
    pocket_volume_db=0.0,
    qwen_volume_db=0.0,
    qwen_model=Path("models/qwen"),
    qwen_reference=Path("reference.wav"),
    qwen_reference_text="Reference words.",
    qwen_streaming_interval_s=0.32,
)


def fake_engine(config: TtsConfig) -> FakeEngine:
    """Builds a `FakeEngine` from the voice and trailing frames of `config`."""
    return FakeEngine(config.voice, config.frames_after_eos)

Rig = tuple[SpeechOutput, FakeEngine, FakeStream]


@pytest.fixture
async def speech(
    monkeypatch,
) -> AsyncIterator[Callable[[bool, TtsConfig], Awaitable[Rig]]]:
    engines: list[FakeEngine] = []
    streams: list[FakeStream] = []
    outputs: list[SpeechOutput] = []

    def engine(config: TtsConfig) -> FakeEngine:
        engines.append(fake_engine(config))
        return engines[-1]

    def player(device: str | int | None, blocksize: int, bus, loop, factory) -> AudioPlayer:
        return AudioPlayer(device, blocksize, bus, loop, recording_factory(streams))

    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": engine, "qwen": engine})
    monkeypatch.setattr(speech_output, "AudioPlayer", player)

    async def start(_: bool = False, config: TtsConfig = TTS) -> Rig:
        output = SpeechOutput(config, RecordingBus())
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


async def speak(
    output: SpeechOutput, stream: FakeStream, text: str
) -> tuple[list[np.ndarray], SpokenResult]:
    """Speaks `text` while pulling the stream and returns its non-silent blocks and result."""
    say = asyncio.create_task(output.say(clauses(spoken(text, "answer")), "U-1"))
    blocks: list[np.ndarray] = []
    while not say.done():
        block = pull(stream, CHUNK)
        if block.any():
            blocks.append(block)
        await asyncio.sleep(0)
    return blocks, await say


async def until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10.0
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.001)


async def test_say_returns_spoken_text_and_first_audio_ts(speech):
    output, engine, stream = await speech(False)
    port: SpeechOutputPort = output
    pumping = asyncio.create_task(pump(stream))
    t0 = time.time()
    result = await asyncio.wait_for(
        port.say(
            clauses(
                spoken("Hello there.", "answer"),
                spoken("How are you?", "answer"),
            ),
            "U-1",
        ),
        2.0,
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


async def clauses(*items: SpokenClause):
    for item in items:
        yield item


def spoken(text: str, lane: Lane) -> SpokenClause:
    return SpokenClause(text=text, lane=lane)


async def test_say_plays_each_clause_on_its_lane(speech):
    output, engine, stream = await speech(False)
    pumping = asyncio.create_task(pump(stream))
    result = await asyncio.wait_for(
        output.say(
            clauses(
                SpokenClause(text="Right, one moment.", lane="bridge", opener=True),
                SpokenClause(text="The answer is four.", lane="answer"),
            ),
            "U-1",
        ),
        2.0,
    )
    pumping.cancel()
    assert engine.texts == ["Right, one moment.", "The answer is four."]
    assert result.text_spoken == "Right, one moment. The answer is four."
    assert not result.was_stopped


async def test_engine_receives_voice_and_frames_after_eos(speech):
    _, engine, _ = await speech(False)
    assert (engine.voice, engine.frames_after_eos) == ("alba", 2)


async def test_the_qwen_engine_is_built_from_the_config(base_config, monkeypatch):
    built: list[TtsConfig] = []

    def factory(config: TtsConfig) -> FakeEngine:
        built.append(config)
        return fake_engine(config)

    monkeypatch.setitem(speech_output.ENGINES, "qwen", factory)
    config = base_config.tts.model_copy(update={"engine": "qwen"})
    output = SpeechOutput(config, RecordingBus())
    assert built == [config]
    await output.close()


async def test_stop_returns_cut_with_played_clauses_and_played_words(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two three four.", "answer"),
                spoken("Five six seven eight.", "answer"),
            ),
            "U-1",
        )
    )
    await until(lambda: engine.finished == 2)
    for _ in range(6):
        pull(stream, CHUNK)
    assert output.is_playing()
    assert output.current_clause_text() == "Five six seven eight."
    cut = output.stop()
    assert cut == PlaybackCut(
        utterance_id="U-1",
        clause_index=1,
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


async def test_current_clause_progress_reports_the_playing_clause_and_fraction(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two three four.", "answer"),
                spoken("Five six seven eight.", "answer"),
            ),
            "U-1",
        )
    )
    await until(lambda: engine.finished == 2)
    for _ in range(6):
        pull(stream, CHUNK)
    assert output.current_clause_progress() == ("Five six seven eight.", 0.5)
    output.stop()
    await asyncio.wait_for(say, 1.0)


async def test_current_clause_progress_is_none_between_clauses(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two three four.", "answer"),
                spoken("Five six seven eight.", "answer"),
            ),
            "U-1",
        )
    )
    await until(lambda: engine.finished == 2)
    for _ in range(4):
        pull(stream, CHUNK)
    assert output.current_clause_progress() is None
    output.stop()
    await asyncio.wait_for(say, 1.0)


async def test_stop_during_bridge_cuts_bridge_and_answer_reports_nothing_spoken(speech):
    output, engine, stream = await speech(False)
    bridge_say = asyncio.create_task(
        output.say(
            clauses(
                SpokenClause(text="Right, one moment.", lane="bridge", opener=True)
            ),
            "B-1",
        )
    )
    answer_say = asyncio.create_task(
        output.say(
            clauses(
                SpokenClause(text="The answer is four.", lane="answer")
            ),
            "A-1",
        )
    )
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
    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": fake_engine})
    output = SpeechOutput(TTS, RecordingBus())
    await output.close()
    await output.close()
    assert tts_threads() == []


async def test_stop_before_start_returns_none(monkeypatch):
    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": fake_engine})
    output = SpeechOutput(TTS, RecordingBus())
    assert output.stop() is None
    await output.close()


async def test_zero_decibels_plays_the_engine_samples_unchanged(speech):
    output, _, stream = await speech(False)
    blocks, _ = await asyncio.wait_for(speak(output, stream, "Hello there."), 2.0)
    assert len(blocks) == 2
    for block in blocks:
        assert np.array_equal(block, SINE)


async def test_the_pocket_volume_scales_every_chunk(speech, monkeypatch):
    config = TTS.model_copy(update={"pocket_volume_db": 12.0})
    output, _, stream = await speech(False, config)
    recorded: list[np.ndarray] = []
    enqueue = output._player.enqueue

    def record(lane, clause_id, utterance_id, samples, final):
        recorded.append(samples)
        enqueue(lane, clause_id, utterance_id, samples, final)

    monkeypatch.setattr(output._player, "enqueue", record)
    blocks, result = await asyncio.wait_for(speak(output, stream, "Hello there."), 2.0)
    assert len(blocks) == 2
    for block in blocks:
        assert np.allclose(block, SINE * 10 ** (12 / 20))
    for samples in recorded:
        if samples.size:
            assert samples.dtype == np.float32
    assert result.text_spoken == "Hello there."


async def test_the_qwen_engine_plays_at_the_qwen_volume(speech):
    config = TTS.model_copy(
        update={"engine": "qwen", "qwen_volume_db": -6.0, "pocket_volume_db": 12.0}
    )
    output, _, stream = await speech(False, config)
    blocks, _ = await asyncio.wait_for(speak(output, stream, "Hello there."), 2.0)
    assert len(blocks) == 2
    for block in blocks:
        assert np.allclose(block, SINE * 10 ** (-6 / 20))


async def test_samples_past_full_scale_clip_at_one(speech):
    config = TTS.model_copy(update={"pocket_volume_db": 30.0})
    output, _, stream = await speech(False, config)
    blocks, _ = await asyncio.wait_for(speak(output, stream, "Hello there."), 2.0)
    assert len(blocks) == 2
    for block in blocks:
        assert block.min() >= -1.0
        assert block.max() <= 1.0
        assert block.max() == 1.0
        assert block.min() == -1.0


async def test_the_volume_keeps_the_playing_edge_and_progress(speech):
    config = TTS.model_copy(update={"pocket_volume_db": 12.0})
    output, engine, stream = await speech(False, config)
    bus = output._bus
    say = asyncio.create_task(output.say(clauses(spoken("Hello there.", "answer")), "U-1"))
    await until(lambda: engine.finished == 1)
    pull(stream, CHUNK)
    await asyncio.sleep(0)
    assert bus.edges() == [True]
    pumping = asyncio.create_task(pump(stream))
    result = await asyncio.wait_for(say, 2.0)
    pumping.cancel()
    assert output._player.progress() == {"U-1-0": 1.0}
    pull(stream, CHUNK)
    await asyncio.sleep(0)
    assert bus.edges() == [True, False]
    assert result.text_spoken == "Hello there."
