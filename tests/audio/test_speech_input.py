import asyncio
import threading
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import sounddevice as sd

from jarvis.audio import SpeechInput, speech_input, streaming_transcriber
from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Correction,
    Event,
    FinalTranscript,
    PartialTranscript,
    SpeechInputPort,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    Token,
    VadFrame,
    Word,
)

BLOCK_S = BLOCK_SIZE / SAMPLE_RATE


def tone(amplitude: float) -> np.ndarray:
    t = np.arange(BLOCK_SIZE) / SAMPLE_RATE
    return (amplitude * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


SILENCE = np.zeros(BLOCK_SIZE, dtype=np.float32)


class FakeMic:
    """`MicStream` whose `on_block` the test calls directly; `last` is the latest instance."""

    def __init__(self, device: str | int | None, on_block, stream_factory):
        self.on_block = on_block
        FakeMic.last = self

    def start(self):
        """Does nothing."""

    def stop(self):
        """Does nothing."""


class FakeVad:
    """`VadModel` whose probability is the peak amplitude of the block."""

    def probability(self, block: np.ndarray) -> float:
        """Returns the peak absolute sample of `block`."""
        return float(np.abs(block).max())

    def reset(self):
        """Does nothing."""


class FakeTranscriber:
    """`StreamingTranscriber` that records its calls; `last` is the latest instance."""

    def __init__(
        self,
        model_dir: Path,
        chunk_s: float,
        context: tuple[int, int],
        window_s: float = 30.0,
        overlap_s: float = 2.0,
    ):
        self.model_dir = model_dir
        self.began: list[tuple[str, float]] = []
        self.fed: list[np.ndarray] = []
        self.abandoned = 0
        FakeTranscriber.last = self

    def start(self, on_partial):
        """Keeps `on_partial` for the test to call."""
        self.on_partial = on_partial

    def begin(self, utterance_id: str, start_ts: float):
        """Records the utterance start."""
        self.began.append((utterance_id, start_ts))

    def feed(self, audio: np.ndarray):
        """Records the fed audio."""
        self.fed.append(audio)

    def finish(
        self, audio: np.ndarray, silences: tuple[tuple[float, float], ...] = ()
    ) -> Future[FinalTranscript]:
        """Returns a resolved future holding the final transcript "hello"."""
        utterance_id, start_ts = self.began[-1]
        future: Future[FinalTranscript] = Future()
        future.set_result(
            FinalTranscript(
                ts=0.0,
                utterance_id=utterance_id,
                text="hello",
                raw_text="hello",
                words=[],
                tokens=[],
                corrections=[],
                t_start=start_ts,
                t_end=start_ts + len(audio) / SAMPLE_RATE,
                mean_confidence=None,
            )
        )
        return future

    def abandon(self):
        """Counts the call."""
        self.abandoned += 1

    def stop(self):
        """Does nothing."""


class FakeMatcher:
    """`LexiconMatcher` that spells "hello" as "Hello" and records the words and finals."""

    def __init__(self):
        self.received: list[FinalTranscript] = []
        self.words: list[list[Word]] = []

    def correct_words(self, words: list[Word]) -> tuple[str, list[Correction]]:
        """Records `words` and returns them as "Hello" with its correction."""
        self.words.append(words)
        return "Hello", [_hello()]

    def correct(self, final: FinalTranscript) -> FinalTranscript:
        """Records `final` and returns it with "hello" corrected to "Hello"."""
        self.received.append(final)
        return final.model_copy(update={"text": "Hello", "corrections": [_hello()]})


def _hello() -> Correction:
    return Correction(
        raw_span="hello",
        term="Hello",
        term_id="L-1",
        alias_id=None,
        method="fuzzy",
        cost=0.1,
        start_ts=100.0,
        end_ts=100.3,
        start=0,
        end=5,
    )


class Playback:
    """The `playing` callable of `SpeechInput`; `on` says whether a lane plays."""

    def __init__(self):
        self.on = False

    def playing(self) -> bool:
        """Returns `on`."""
        return self.on


class Gate:
    """The owner's listening mute, as `SpeechInput` reads it."""

    def __init__(self):
        self.muted = False


def mute(speech: SpeechInput, gate: Gate, muted: bool):
    """Moves the owner's gate and applies its reset, as `Listening` does."""
    gate.muted = muted
    speech.set_user_muted(muted)


@pytest.fixture
def playback() -> Playback:
    return Playback()


@pytest.fixture
def gate() -> Gate:
    return Gate()


@pytest.fixture
def matcher() -> FakeMatcher:
    return FakeMatcher()


@pytest.fixture
def config() -> JarvisConfig:
    return JarvisConfig.load(Path("config/jarvis.yaml"))


@pytest.fixture
async def setup(monkeypatch, config, matcher, playback, gate):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    speech = SpeechInput(
        config.audio,
        config.listen,
        Path("models"),
        bus,
        matcher,
        matcher,
        playback.playing,
        lambda: gate.muted,
    )
    await speech.load()
    speech.open()
    yield speech, events
    await speech.stop()


class Recorder:
    """Collects every event published on the bus."""

    def __init__(self, bus: EventBus):
        self._bus = bus
        self._subscription = bus.subscribe(Event)

    async def drain(self) -> list[Event]:
        """Returns the events published since the previous drain."""
        subscription, self._subscription = self._subscription, self._bus.subscribe(Event)
        subscription.close()
        return [e async for e in subscription]


class Feeder:
    """Delivers blocks through the fake microphone, 32 ms apart from ts 100.0."""

    def __init__(self):
        self.n = 0

    async def __call__(self, *blocks: np.ndarray):
        """Delivers `blocks` and lets the loop process them."""
        for block in blocks:
            FakeMic.last.on_block(block, 100.0 + self.n * BLOCK_S)
            self.n += 1
        await asyncio.sleep(0)


def edges(queued: list[Event]) -> list[Event]:
    return [e for e in queued if isinstance(e, SpeechStarted | SpeechStopped)]


async def test_satisfies_the_port(setup):
    speech, _ = setup
    port: SpeechInputPort = speech
    assert port is speech
    assert FakeTranscriber.last.model_dir == Path("models/parakeet-tdt-0.6b-v3")


async def test_vad_frame_per_block_and_speech_edges(setup):
    speech, events = setup
    feed = Feeder()
    await feed(SILENCE, tone(0.9), tone(0.9), tone(0.9), SILENCE, SILENCE)
    queued = await events.drain()
    frames = [e for e in queued if isinstance(e, VadFrame)]
    assert len(frames) == 6
    assert frames[1].prob == pytest.approx(0.9, abs=0.01)
    assert not any(frame.muted for frame in frames)
    started, stopped = edges(queued)
    assert started.utterance_id == stopped.utterance_id
    assert started.utterance_id.startswith("U-")
    assert started.onset_ts == pytest.approx(100.0 + BLOCK_S)
    assert stopped.offset_ts == pytest.approx(100.0 + 4 * BLOCK_S)


async def test_utterance_opens_with_pre_roll_and_streams_every_block(setup):
    speech, _ = setup
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9))
    transcriber = FakeTranscriber.last
    [(_, start_ts)] = transcriber.began
    assert start_ts == pytest.approx(100.0 + 22 * BLOCK_S - 0.3)
    assert [len(audio) for audio in transcriber.fed] == [4800, BLOCK_SIZE]
    assert len(speech.recent_audio(8.0)) == 4800 + BLOCK_SIZE


async def test_resumed_speech_continues_the_same_utterance(setup):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9), SILENCE, SILENCE, SILENCE, tone(0.9), tone(0.9))
    started, stopped, resumed = edges(await events.drain())
    assert isinstance(resumed, SpeechStarted)
    assert started.utterance_id == stopped.utterance_id == resumed.utterance_id
    assert len(FakeTranscriber.last.began) == 1


async def test_speech_stop_publishes_the_segment_from_onset_to_offset(setup):
    speech, events = setup
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE, SILENCE)
    queued = await events.drain()
    [stopped] = [e for e in queued if isinstance(e, SpeechStopped)]
    [segment] = [e for e in queued if isinstance(e, SpeechSegment)]
    assert segment.utterance_id == stopped.utterance_id
    assert segment.segment_id.startswith("SG-")
    assert segment.start_ts == pytest.approx(100.0 + 20 * BLOCK_S)
    assert segment.end_ts == stopped.offset_ts == pytest.approx(100.0 + 23 * BLOCK_S)
    np.testing.assert_allclose(segment.samples, np.concatenate([tone(0.9)] * 3))


async def test_partials_are_published_for_the_open_utterance(setup, matcher):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    word = Word(text="hello", start_ts=100.0, end_ts=100.3)
    token = Token(text=" hello", start_ts=100.0, end_ts=100.3, confidence=0.9)
    thread = threading.Thread(
        target=FakeTranscriber.last.on_partial, args=("hello", [word], [token], 100.3)
    )
    thread.start()
    thread.join()
    await asyncio.sleep(0)
    [partial] = [e for e in await events.drain() if isinstance(e, PartialTranscript)]
    [(utterance_id, _)] = FakeTranscriber.last.began
    assert (partial.utterance_id, partial.text, partial.raw_text) == (
        utterance_id,
        "Hello",
        "hello",
    )
    assert (partial.words, partial.tokens) == ([word], [token])
    assert [correction.term for correction in partial.corrections] == ["Hello"]
    assert matcher.words == [[word]]


async def test_flush_publishes_the_corrected_final_and_closes_the_utterance(setup, matcher):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9), SILENCE, SILENCE)
    final = await speech.flush()
    [raw] = matcher.received
    assert (raw.text, raw.corrections) == ("hello", [])
    assert (final.text, final.raw_text) == ("Hello", "hello")
    assert [correction.term for correction in final.corrections] == ["Hello"]
    assert [e for e in await events.drain() if isinstance(e, FinalTranscript)] == [final]
    assert len(speech.recent_audio(8.0)) == 0
    await feed(tone(0.9), tone(0.9))
    first, second = FakeTranscriber.last.began
    assert first[0] == final.utterance_id
    assert second[0] != final.utterance_id


async def test_muted_blocks_skip_vad_and_publish_muted_frames(setup):
    speech, events = setup
    feed = Feeder()
    speech.set_muted(True)
    await feed(tone(0.9), tone(0.9), tone(0.9))
    queued = await events.drain()
    assert [(e.prob, e.muted) for e in queued] == [(0.0, True)] * 3
    assert FakeTranscriber.last.began == []
    assert len(speech.recent_audio(8.0)) == 0
    speech.set_muted(False)
    await feed(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1


async def test_block_dropped_during_playback_abandons_the_open_utterance(setup, playback):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    playback.on = True
    await feed(tone(0.9), tone(0.9))
    queued = await events.drain()
    assert [(e.prob, e.muted) for e in queued if isinstance(e, VadFrame)][2:] == [(0.0, True)] * 2
    assert FakeTranscriber.last.abandoned == 1
    assert len(speech.recent_audio(8.0)) == 0
    playback.on = False
    await feed(tone(0.9), tone(0.9))
    [started] = edges(await events.drain())
    first, second = FakeTranscriber.last.began
    assert started.utterance_id == second[0] != first[0]


async def test_muting_abandons_the_open_utterance(setup):
    speech, _ = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    speech.set_muted(True)
    await feed(tone(0.9))
    assert FakeTranscriber.last.abandoned == 1
    assert len(speech.recent_audio(8.0)) == 0


async def test_user_mute_routes_blocks_to_vad_and_unmute_listens_at_once(setup, gate):
    speech, events = setup
    feed = Feeder()
    mute(speech, gate, True)
    await feed(tone(0.9), tone(0.9), tone(0.9))
    queued = await events.drain()
    assert [(round(e.prob, 2), e.muted) for e in queued] == [(0.9, True)] * 3
    assert len(FakeTranscriber.last.began) == 1
    mute(speech, gate, False)
    await feed(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1


async def test_user_mute_abandons_the_open_utterance(setup, gate):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    mute(speech, gate, True)
    await feed(tone(0.9))
    assert FakeTranscriber.last.abandoned == 1
    assert len(speech.recent_audio(8.0)) == 0
    await events.drain()
    await feed(tone(0.9), tone(0.9))
    assert edges(await events.drain()) == []


async def test_half_duplex_mute_holds_after_user_unmute(setup, gate):
    speech, events = setup
    feed = Feeder()
    speech.set_muted(True)
    mute(speech, gate, True)
    mute(speech, gate, False)
    await feed(tone(0.9), tone(0.9))
    queued = await events.drain()
    assert [(e.prob, e.muted) for e in queued] == [(0.0, True)] * 2
    speech.set_muted(False)
    await feed(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1


async def test_blocks_flow_during_playback_with_voice_barge_in(monkeypatch, config, matcher):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    audio = config.audio.model_copy(update={"voice_barge_in": True})
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    speech = SpeechInput(
        audio, config.listen, Path("models"), bus, matcher, matcher, lambda: True, lambda: False
    )
    await speech.load()
    speech.open()
    await Feeder()(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1
    assert FakeTranscriber.last.abandoned == 0
    await speech.stop()


async def test_recent_audio_returns_the_last_8_s(setup):
    speech, _ = setup
    feed = Feeder()
    await feed(*[tone(0.9)] * 320)
    audio = speech.recent_audio(8.0)
    assert len(audio) == 8 * SAMPLE_RATE
    assert audio.dtype == np.float32


async def test_barge_in_mode_raises_the_start_threshold(setup):
    speech, events = setup
    feed = Feeder()
    speech.set_barge_in_mode(True)
    await feed(tone(0.8), tone(0.8), tone(0.8))
    assert edges(await events.drain()) == []
    await feed(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1


async def test_microphone_open_failure_leaves_no_stt_thread(monkeypatch, config, matcher):
    def denied(**kwargs):
        raise sd.PortAudioError("microphone permission denied")

    monkeypatch.setattr(streaming_transcriber, "from_pretrained", lambda path: object())
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    bus = EventBus(asyncio.get_running_loop())
    speech = SpeechInput(
        config.audio,
        config.listen,
        Path("models"),
        bus,
        matcher,
        matcher,
        lambda: False,
        lambda: False,
        denied,
    )
    await speech.load()
    with pytest.raises(sd.PortAudioError, match="permission denied"):
        speech.open()
    assert "stt" in [thread.name for thread in threading.enumerate()]
    await speech.stop()
    await speech.stop()
    assert "stt" not in [thread.name for thread in threading.enumerate()]


async def test_abandon_drops_the_utterance(setup):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    speech.abandon()
    assert FakeTranscriber.last.abandoned == 1
    assert len(speech.recent_audio(8.0)) == 0
    await feed(tone(0.9), tone(0.9))
    assert len(FakeTranscriber.last.began) == 2


class PairLexicon:
    """Lexicon stand-in that replaces the two words `new york` with `NYC`."""

    def correct_words(self, words: list[Word]) -> tuple[str, list[Correction]]:
        """Returns the corrected text and one correction per replaced pair."""
        texts: list[str] = []
        corrections: list[Correction] = []
        index = 0
        offset = 0
        while index < len(words):
            pair = words[index : index + 2]
            if [word.text for word in pair] == ["new", "york"]:
                corrections.append(
                    Correction(
                        raw_span="new york",
                        term="NYC",
                        term_id="L-1",
                        alias_id=None,
                        method="fuzzy",
                        cost=0.1,
                        start_ts=pair[0].start_ts,
                        end_ts=pair[1].end_ts,
                        start=offset,
                        end=offset + 3,
                    )
                )
                texts.append("NYC")
                offset += 4
                index += 2
            else:
                texts.append(words[index].text)
                offset += len(words[index].text) + 1
                index += 1
        return " ".join(texts), corrections


def tail_input(tail: int) -> SpeechInput:
    """Returns a `SpeechInput` holding only what `_correct_partial` reads."""
    speech = object.__new__(SpeechInput)
    speech._config = SimpleNamespace(partial_tail_words=tail)
    speech._lexicon = PairLexicon()
    speech._reset_partial_correction()
    return speech


@pytest.mark.parametrize(
    "spoken", ["a b new york c d e f g", "new york a b c d e f", "a b c d e f new york"]
)
def test_a_two_word_term_keeps_its_correction_as_it_settles(spoken: str):
    speech = tail_input(3)
    every = [
        Word(text=text, start_ts=float(i), end_ts=i + 0.5)
        for i, text in enumerate(spoken.split())
    ]
    for end in range(1, len(every) + 1):
        text, corrections = speech._correct_partial(every[:end])
        whole, _ = PairLexicon().correct_words(every[:end])
        assert text == whole
        assert all(text[c.start : c.end] == c.term for c in corrections)
