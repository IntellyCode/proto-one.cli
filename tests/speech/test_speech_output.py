import asyncio
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.config.speech_config import SpeechConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import (
    PlaybackCut,
    SpeechOutputPort,
    SpokenClause,
    SpokenResult,
)
from jarvis.speech import SpeechOutput, speech_output
from jarvis.speech.audio_player import RAMP, SAMPLE_RATE, AudioPlayer
from tests.speech.fakes import (
    CHUNK,
    SINE,
    FakeEngine,
    FakeStream,
    RecordingBus,
    pull,
    recording_factory,
)

AUDIO = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").audio

TTS = TtsConfig(
    engine="pocket",
    voice="alba",
    output_device=None,
    blocksize=CHUNK,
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

SPEECH = SpeechConfig(
    paragraph_pause_s=1.2,
    paragraph_pause_sd_s=0.15,
    pocket_chars_per_s=15.5,
    qwen_chars_per_s=14.0,
    speak_queue_s=30.0,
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

    def player(
        device: str | int | None,
        blocksize: int,
        bus,
        loop,
        factory,
        *,
        lead: int,
    ) -> AudioPlayer:
        return AudioPlayer(
            device,
            blocksize,
            bus,
            loop,
            recording_factory(streams),
            lead=lead,
        )

    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": engine, "qwen": engine})
    monkeypatch.setattr(speech_output, "AudioPlayer", player)

    async def start(_: bool = False, config: TtsConfig = TTS) -> Rig:
        output = SpeechOutput(config, SPEECH, RecordingBus())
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
    say = asyncio.create_task(output.say(clauses(spoken(text)), "U-1"))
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
                spoken("Hello there."),
                spoken("How are you?"),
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


def all_sealed(output: SpeechOutput) -> bool:
    return all(state.sealed for state in output._player.states().values())


def sealed(output: SpeechOutput, clause_id: str) -> bool:
    state = output._player.states().get(clause_id)
    return state is not None and state.sealed


def holding(engine: FakeEngine, text: str, gate: threading.Event, chunks: int):
    original = engine.synthesize

    def synthesize(clause: str, stop: threading.Event) -> Iterator[np.ndarray]:
        for index, samples in enumerate(original(clause, stop)):
            if clause == text and index == chunks:
                gate.wait(5.0)
            yield samples

    engine.synthesize = synthesize


async def clauses(*items: SpokenClause):
    for item in items:
        yield item


def spoken(text: str) -> SpokenClause:
    return SpokenClause(text=text)


async def test_the_result_text_holds_the_clauses_as_the_model_wrote_them(speech):
    output, engine, stream = await speech(False)
    pumping = asyncio.create_task(pump(stream))
    result = await asyncio.wait_for(
        output.say(
            clauses(
                SpokenClause(text="Hi Morgan,.", written="Hi Morgan,\n"),
                SpokenClause(text="Best.", written="Best,\nDenis"),
            ),
            "U-1",
        ),
        2.0,
    )
    pumping.cancel()
    assert engine.texts == ["Hi Morgan,.", "Best."]
    assert result.text_spoken == "Hi Morgan,\nBest,\nDenis"


async def test_say_plays_each_clause_in_order(speech):
    output, engine, stream = await speech(False)
    pumping = asyncio.create_task(pump(stream))
    result = await asyncio.wait_for(
        output.say(
            clauses(
                SpokenClause(text="Right, one moment.", opener=True),
                SpokenClause(text="The answer is four."),
            ),
            "U-1",
        ),
        2.0,
    )
    pumping.cancel()
    assert engine.texts == ["Right, one moment.", "The answer is four."]
    assert result.text_spoken == "Right, one moment. The answer is four."
    assert not result.was_stopped


async def test_each_clause_logs_its_synthesis_timing_without_its_text(speech):
    output, _, stream = await speech(False)
    pumping = asyncio.create_task(pump(stream))
    messages: list[str] = []
    sink = logger.add(lambda message: messages.append(message.record["message"]))
    try:
        await asyncio.wait_for(
            output.say(clauses(SpokenClause(text="The answer is four.")), "U-1"),
            2.0,
        )
        await until(lambda: any(m.startswith("Clause synthesised:") for m in messages))
    finally:
        pumping.cancel()
        logger.remove(sink)
    synthesised = [m for m in messages if m.startswith("Clause synthesised:")]
    assert len(synthesised) == 1
    assert "clause=U-1-0 chars=19" in synthesised[0]
    assert "The answer" not in synthesised[0]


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
    output = SpeechOutput(config, SPEECH, RecordingBus())
    assert built == [config]
    await output.close()


async def test_a_qwen_player_buffers_the_configured_lead(speech):
    config = TTS.model_copy(update={"engine": "qwen"})
    output, _, _ = await speech(False, config)
    assert output._player._lead == round(config.qwen_lead_ms * 24)


async def test_a_pocket_player_starts_on_its_first_samples(speech):
    output, _, _ = await speech(False)
    assert output._player._lead == 0


async def test_stop_returns_cut_with_played_clauses_and_played_words(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two three four."),
                spoken("Five six seven eight."),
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


async def test_a_held_clause_stays_silent_until_released(speech):
    output, engine, stream = await speech(False)
    output.hold(True)
    say = asyncio.create_task(output.say(clauses(spoken("One two three four.")), "U-1"))
    await until(lambda: engine.finished == 1)
    assert np.all(pull(stream, CHUNK) == 0.0)
    assert not output.is_playing() and not output.audio_started()
    output.hold(False)
    assert pull(stream, CHUNK).any() and output.is_playing()
    output.stop()
    await asyncio.wait_for(say, 1.0)


async def test_a_stop_ends_a_reply_that_is_held(speech):
    output, engine, stream = await speech(False)
    output.hold(True)
    say = asyncio.create_task(output.say(clauses(spoken("One two three four.")), "U-1"))
    await until(lambda: engine.finished == 1)
    assert output.stop() is None
    result = await asyncio.wait_for(say, 1.0)
    assert result.was_stopped and result.text_spoken == ""


async def test_current_clause_text_reads_the_playing_clause(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two three four."),
                spoken("Five six seven eight."),
            ),
            "U-1",
        )
    )
    await until(lambda: engine.finished == 2)
    for _ in range(6):
        pull(stream, CHUNK)
    assert output.current_clause_text() == "Five six seven eight."
    output.stop()
    await asyncio.wait_for(say, 1.0)


async def test_current_clause_text_is_none_between_clauses(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two three four."),
                spoken("Five six seven eight."),
            ),
            "U-1",
        )
    )
    await until(lambda: engine.finished == 2)
    for _ in range(4):
        pull(stream, CHUNK)
    assert output.current_clause_text() is None
    output.stop()
    await asyncio.wait_for(say, 1.0)


async def test_stop_cuts_the_first_utterance_and_the_waiting_one_reports_nothing_spoken(speech):
    output, engine, stream = await speech(False)
    first_say = asyncio.create_task(
        output.say(
            clauses(SpokenClause(text="Right, one moment.", opener=True)),
            "F-1",
        )
    )
    second_say = asyncio.create_task(
        output.say(
            clauses(SpokenClause(text="The answer is four.")),
            "A-1",
        )
    )
    await until(lambda: engine.finished == 2)
    pull(stream, CHUNK)
    cut = output.stop()
    assert cut is not None
    assert cut.utterance_id == "F-1"
    first_result, second_result = await asyncio.wait_for(asyncio.gather(first_say, second_say), 1.0)
    assert first_result.cut == cut
    assert second_result.was_stopped
    assert second_result.text_spoken == ""
    assert second_result.cut is None
    assert second_result.first_audio_ts is None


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
    output = SpeechOutput(TTS, SPEECH, RecordingBus())
    await output.close()
    await output.close()
    assert tts_threads() == []


async def test_stop_before_start_returns_none(monkeypatch):
    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": fake_engine})
    output = SpeechOutput(TTS, SPEECH, RecordingBus())
    assert output.stop() is None
    await output.close()


async def test_zero_decibels_plays_the_engine_samples_unchanged(speech):
    output, _, stream = await speech(False)
    blocks, _ = await asyncio.wait_for(speak(output, stream, "Hello there."), 2.0)
    assert len(blocks) == 2
    assert np.array_equal(blocks[0][RAMP:], SINE[RAMP:])
    assert np.array_equal(blocks[1][:-RAMP], SINE[:-RAMP])


async def test_a_kept_clip_plays_without_an_engine_call(speech):
    output, engine, stream = await speech(False)
    await output.keep("Good morning.")
    assert engine.texts == ["Good morning."]
    blocks, result = await asyncio.wait_for(speak(output, stream, "Good morning."), 2.0)
    assert engine.texts == ["Good morning."]
    assert len(blocks) == 2
    assert np.array_equal(blocks[0][RAMP:], SINE[RAMP:])
    assert result.text_spoken == "Good morning."


async def test_a_clause_without_a_kept_clip_synthesises(speech):
    output, engine, stream = await speech(False)
    await output.keep("Good morning.")
    await asyncio.wait_for(speak(output, stream, "Good evening."), 2.0)
    assert engine.texts == ["Good morning.", "Good evening."]


async def test_a_kept_clip_carries_the_volume_it_was_rendered_at(speech):
    config = TTS.model_copy(update={"pocket_volume_db": 12.0})
    output, _, stream = await speech(False, config)
    await output.keep("Here.")
    blocks, _ = await asyncio.wait_for(speak(output, stream, "Here."), 2.0)
    assert np.allclose(blocks[0][RAMP:-RAMP], (SINE * 10 ** (12 / 20))[RAMP:-RAMP])


async def test_the_pocket_volume_scales_every_chunk(speech, monkeypatch):
    config = TTS.model_copy(update={"pocket_volume_db": 12.0})
    output, _, stream = await speech(False, config)
    recorded: list[np.ndarray] = []
    enqueue = output._player.enqueue

    def record(clause_id, utterance_id, samples, final):
        recorded.append(samples)
        enqueue(clause_id, utterance_id, samples, final)

    monkeypatch.setattr(output._player, "enqueue", record)
    blocks, result = await asyncio.wait_for(speak(output, stream, "Hello there."), 2.0)
    assert len(blocks) == 2
    scaled = SINE * 10 ** (12 / 20)
    assert np.allclose(blocks[0][RAMP:], scaled[RAMP:])
    assert np.allclose(blocks[1][:-RAMP], scaled[:-RAMP])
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
    scaled = SINE * 10 ** (-6 / 20)
    assert np.allclose(blocks[0][RAMP:], scaled[RAMP:])
    assert np.allclose(blocks[1][:-RAMP], scaled[:-RAMP])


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
    say = asyncio.create_task(output.say(clauses(spoken("Hello there.")), "U-1"))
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


class GatedEngine:
    """Yields one sine chunk, waits for `gate`, then yields a second chunk."""

    def __init__(self, gate: threading.Event):
        self.gate = gate

    def load(self):
        """Returns at once."""

    def synthesize(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]:
        """Yields a chunk, waits for the gate and yields another."""
        yield SINE
        self.gate.wait(5.0)
        yield SINE


async def refuse_sleep(seconds: float):
    raise AssertionError("the word cut waited")


async def test_a_clause_waiting_for_more_audio_keeps_say_open(monkeypatch):
    gate = threading.Event()
    streams: list[FakeStream] = []

    def player(
        device: str | int | None,
        blocksize: int,
        bus,
        loop,
        factory,
        *,
        lead: int,
    ) -> AudioPlayer:
        return AudioPlayer(
            device,
            blocksize,
            bus,
            loop,
            recording_factory(streams),
            lead=lead,
        )

    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": lambda config: GatedEngine(gate)})
    monkeypatch.setattr(speech_output, "AudioPlayer", player)
    output = SpeechOutput(TTS, SPEECH, RecordingBus())
    await output.start()
    try:
        say = asyncio.create_task(output.say(clauses(spoken("Hello there.")), "U-1"))
        await until(output.is_playing)
        pull(streams[0], CHUNK)
        pull(streams[0], CHUNK)
        assert output.current_clause_text() == "Hello there."
        assert not say.done()
        gate.set()
        pumping = asyncio.create_task(pump(streams[0]))
        result = await asyncio.wait_for(say, 2.0)
        pumping.cancel()
        assert result.text_spoken == "Hello there."
        assert not result.was_stopped
    finally:
        gate.set()
        await output.close()


async def test_a_stop_after_the_last_sample_played_returns_none(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(output.say(clauses(spoken("Hello")), "U-1"))
    await until(lambda: engine.finished == 1 and all_sealed(output))
    pull(stream, CHUNK)
    result = await asyncio.wait_for(say, 2.0)
    assert result.text_spoken == "Hello"
    assert output.is_playing()
    assert output.stop() is None
    assert not output.is_playing()


async def test_a_stop_with_the_first_clause_played_cuts_before_the_queued_second_clause(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(output.say(clauses(spoken("Hello"), spoken("World")), "U-1"))
    await until(lambda: engine.finished == 2 and all_sealed(output))
    pull(stream, CHUNK)
    cut = output.stop()
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.clause_text == "World"
    assert cut.fraction_played == 0.0
    assert cut.spoken_prefix == "Hello"
    result = await asyncio.wait_for(say, 2.0)
    assert result.text_spoken == "Hello"
    assert result.was_stopped
    assert result.cut == cut


async def test_a_stop_during_the_synthesis_of_a_later_clause_cuts_inside_it(speech):
    output, engine, stream = await speech(False)
    gate = threading.Event()
    holding(engine, "World again", gate, 1)
    say = asyncio.create_task(
        output.say(clauses(spoken("Hello there"), spoken("World again")), "U-1")
    )
    try:
        await until(lambda: "U-1-1" in output._player.states())
        pull(stream, 2 * CHUNK + 140)
        cut = output.stop()
        assert cut is not None
        assert cut.clause_index == 1
        assert cut.unsealed is True
        assert 0.0 < cut.fraction_played < 0.95
        assert cut.spoken_prefix == "Hello there"
        result = await asyncio.wait_for(say, 2.0)
        assert result.was_stopped
        assert result.cut == cut
    finally:
        gate.set()
        await until(lambda: not output._feeds)


async def test_speaking_holds_from_say_until_its_result(speech):
    output, engine, stream = await speech(False)
    assert not output.speaking()
    say = asyncio.create_task(output.say(clauses(spoken("Hello")), "U-1"))
    await until(lambda: sealed(output, "U-1-0"))
    assert output.speaking()
    while not say.done():
        pull(stream, CHUNK)
        await asyncio.sleep(0)
    await say
    assert not output.speaking()


async def test_an_engine_error_ends_the_utterance(speech):
    output, engine, stream = await speech(False)

    def synthesize(clause: str, stop: threading.Event) -> Iterator[np.ndarray]:
        raise RuntimeError("engine failed")

    engine.synthesize = synthesize
    with pytest.raises(RuntimeError, match="engine failed"):
        await asyncio.wait_for(output.say(clauses(spoken("Hello there")), "U-1"), 2.0)
    assert not output.speaking()
    assert not output.audio_started()
    assert output._clauses == {}
    assert output._jobs == {}
    assert output.stop() is None


async def test_a_feed_error_ends_the_utterance_and_its_audio(speech):
    output, engine, stream = await speech(False)

    async def broken() -> AsyncIterator[SpokenClause]:
        yield spoken("Hello there")
        raise RuntimeError("stream failed")

    with pytest.raises(RuntimeError, match="stream failed"):
        await asyncio.wait_for(output.say(broken(), "U-1"), 2.0)
    assert not output.speaking()
    assert not output.is_playing()
    assert output._texts == {}


async def test_audio_started_holds_from_the_first_sample_until_the_result(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(output.say(clauses(spoken("Hello there")), "U-1"))
    await until(lambda: sealed(output, "U-1-0"))
    assert output.speaking()
    assert not output.audio_started()
    pull(stream, CHUNK)
    await until(output.audio_started)
    while not say.done():
        pull(stream, CHUNK)
        await asyncio.sleep(0)
    await say
    assert not output.audio_started()
    assert not output.speaking()


async def test_a_cancelled_say_stops_the_audio_and_closes_the_utterance(speech):
    output, engine, stream = await speech(False)
    say = asyncio.create_task(output.say(clauses(spoken("one two three four five six")), "U-1"))
    await until(lambda: sealed(output, "U-1-0"))
    pull(stream, CHUNK)
    assert output.is_playing()
    say.cancel()
    with pytest.raises(asyncio.CancelledError):
        await say
    assert not output.speaking()
    assert not output.audio_started()
    assert not output.is_playing()
    assert output._clauses == {}
    assert output._jobs == {}


async def test_a_cue_sounds_on_the_stream_and_leaves_the_reply_state_alone(speech):
    output, _, stream = await speech()
    output.play_cue(np.full(CHUNK, 0.25, np.float32))
    assert not output.is_playing()
    assert pull(stream, CHUNK).tolist() == pytest.approx([0.25] * CHUNK)
    assert not output.is_playing()
    assert not pull(stream, CHUNK).any()
    assert output._bus.events == []


async def test_a_cue_before_start_and_after_close_plays_nothing(speech):
    started, _, _ = await speech()
    unstarted = SpeechOutput(TTS, SPEECH, RecordingBus())
    unstarted.play_cue(np.ones(CHUNK, np.float32))
    await started.close()
    started.play_cue(np.ones(CHUNK, np.float32))


async def test_the_first_sentence_speaks_alone_then_queued_sentences_group_to_a_break(speech):
    output, engine, stream = await speech(False)
    gate = threading.Event()
    holding(engine, "One two.", gate, 1)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two."),
                spoken("Three four."),
                SpokenClause(text="Five six.", written="Five six.\n\n"),
                spoken("Seven eight."),
            ),
            "U-1",
        )
    )
    pumping = asyncio.create_task(pump(stream))
    try:
        await until(lambda: len(output._pending.get("U-1", [])) == 3)
        gate.set()
        result = await asyncio.wait_for(say, 5.0)
    finally:
        gate.set()
        pumping.cancel()
    assert engine.texts == ["One two.", "Three four. Five six.", "Seven eight."]
    assert result.text_spoken == "One two. Three four. Five six.\n\nSeven eight."


async def test_a_paragraph_break_plays_one_pause_within_the_clip_range(speech, monkeypatch):
    output, _, stream = await speech(False)
    pauses: list[np.ndarray] = []
    enqueue_silence = output._player.enqueue_silence

    def record(samples):
        pauses.append(samples)
        enqueue_silence(samples)

    monkeypatch.setattr(output._player, "enqueue_silence", record)
    pumping = asyncio.create_task(pump(stream))
    try:
        await asyncio.wait_for(
            output.say(
                clauses(
                    spoken("One two."),
                    SpokenClause(text="Three four.", written="Three four.\n\n"),
                    spoken("Five six."),
                ),
                "U-1",
            ),
            5.0,
        )
    finally:
        pumping.cancel()
    assert len(pauses) == 1
    assert not pauses[0].any()
    assert 0.9 * SAMPLE_RATE <= len(pauses[0]) <= 1.5 * SAMPLE_RATE


async def test_a_stop_inside_a_group_cuts_at_the_group_clause(speech):
    output, engine, stream = await speech(False)
    gate = threading.Event()
    holding(engine, "Three four. Five six.", gate, 1)
    say = asyncio.create_task(
        output.say(
            clauses(
                spoken("One two."),
                spoken("Three four."),
                spoken("Five six."),
            ),
            "U-1",
        )
    )
    try:
        await until(lambda: "U-1-1" in output._player.states())
        pull(stream, 2 * CHUNK + 140)
        cut = output.stop()
        assert cut is not None
        assert cut.clause_index == 1
        assert cut.clause_text == "Three four. Five six."
        assert cut.unsealed is True
        assert cut.spoken_prefix.startswith("One two.")
        result = await asyncio.wait_for(say, 2.0)
        assert result.was_stopped
    finally:
        gate.set()
        await until(lambda: not output._feeds)


async def test_unplayed_s_counts_the_characters_of_clauses_not_yet_played(speech):
    output, engine, stream = await speech(False)
    gate = threading.Event()
    holding(engine, "One two.", gate, 1)
    assert output.unplayed_s() == 0.0
    say = asyncio.create_task(
        output.say(clauses(spoken("One two."), spoken("Three four five six.")), "U-1")
    )
    try:
        await until(lambda: len(output._pending.get("U-1", [])) == 1)
        waiting = output.unplayed_s()
        assert waiting > len("Three four five six.") / 15.5
        gate.set()
        pull(stream, 3 * CHUNK)
        assert output.unplayed_s() < waiting
        pumping = asyncio.create_task(pump(stream))
        await asyncio.wait_for(say, 5.0)
        pumping.cancel()
    finally:
        gate.set()
    assert output.unplayed_s() == 0.0


async def test_the_pause_after_an_idle_gap_is_the_draw_less_the_gap(speech, monkeypatch):
    output, _, stream = await speech(False)
    pauses: list[int] = []
    enqueue_silence = output._player.enqueue_silence

    def record(samples):
        pauses.append(len(samples))
        enqueue_silence(samples)

    monkeypatch.setattr(output._player, "enqueue_silence", record)
    monkeypatch.setattr(output, "_pause_s", lambda: 1.0)
    monkeypatch.setattr(output._player, "idle_since", lambda: 0.4)
    pumping = asyncio.create_task(pump(stream))
    try:
        await asyncio.wait_for(
            output.say(
                clauses(
                    SpokenClause(text="One two.", written="One two.\n\n"),
                    spoken("Three four."),
                ),
                "U-1",
            ),
            5.0,
        )
    finally:
        pumping.cancel()
    assert pauses == [round(0.6 * SAMPLE_RATE)]


async def test_no_pause_plays_after_an_idle_gap_longer_than_the_draw(speech, monkeypatch):
    output, _, stream = await speech(False)
    pauses: list[int] = []
    monkeypatch.setattr(output._player, "enqueue_silence", lambda s: pauses.append(len(s)))
    monkeypatch.setattr(output, "_pause_s", lambda: 1.0)
    monkeypatch.setattr(output._player, "idle_since", lambda: 2.5)
    pumping = asyncio.create_task(pump(stream))
    try:
        await asyncio.wait_for(
            output.say(
                clauses(
                    SpokenClause(text="One two.", written="One two.\n\n"),
                    spoken("Three four."),
                ),
                "U-1",
            ),
            5.0,
        )
    finally:
        pumping.cancel()
    assert pauses == []


def line(text: str, speech_id: str, written: str | None = None) -> SpokenClause:
    return SpokenClause(text=text, written=written, speech_id=speech_id)


async def test_a_group_never_joins_the_clauses_of_two_speak_calls(speech):
    output, engine, stream = await speech(False)
    gate = threading.Event()
    holding(engine, "One two.", gate, 1)
    say = asyncio.create_task(
        output.say(
            clauses(line("One two.", "S1"), line("Three four.", "S1"), line("Five six.", "S2")),
            "U-1",
        )
    )
    pumping = asyncio.create_task(pump(stream))
    try:
        await until(lambda: len(output._pending.get("U-1", [])) == 2)
        gate.set()
        await asyncio.wait_for(say, 5.0)
    finally:
        gate.set()
        pumping.cancel()
    assert engine.texts == ["One two.", "Three four.", "Five six."]


async def test_the_result_lists_the_speak_calls_that_played_in_full(speech):
    output, _, stream = await speech(False)
    pumping = asyncio.create_task(pump(stream))
    try:
        result = await asyncio.wait_for(
            output.say(
                clauses(line("One two.", "S1"), line("Three four.", "S1"), line("Five.", "S2")),
                "U-1",
            ),
            5.0,
        )
    finally:
        pumping.cancel()
    assert result.played_ids == ["S1", "S2"]


async def test_a_stop_names_the_speak_call_it_fell_in_and_the_result_lists_the_calls_before_it(
    speech,
):
    output, engine, stream = await speech(False)
    gate = threading.Event()
    holding(engine, "Three four five six.", gate, 1)
    say = asyncio.create_task(
        output.say(
            clauses(line("One two.", "S1"), line("Three four five six.", "S2")),
            "U-1",
        )
    )
    try:
        await until(lambda: "U-1-1" in output._player.states())
        pull(stream, 4 * CHUNK)
        cut = output.stop()
        assert cut is not None
        assert (cut.speech_id, cut.clause_index) == ("S2", 1)
        assert (cut.spoken_prefix, cut.speech_prefix) == ("One two.", "")
        result = await asyncio.wait_for(say, 2.0)
        assert result.played_ids == ["S1"]
    finally:
        gate.set()
        await until(lambda: not output._feeds)


async def test_a_clause_start_carries_the_paragraph_break_that_ends_its_written_text(speech):
    output, _, stream = await speech(False)
    pumping = asyncio.create_task(pump(stream))
    try:
        await asyncio.wait_for(
            output.say(
                clauses(
                    spoken("One two."),
                    SpokenClause(text="Three four.", written="Three four.\n\n"),
                    spoken("Five six."),
                ),
                "U-1",
            ),
            5.0,
        )
        await asyncio.sleep(0.05)
    finally:
        pumping.cancel()
    assert [event.text for event in output._bus.clauses()] == [
        "One two.",
        "Three four.\n\n",
        "Five six.",
    ]
