from collections.abc import AsyncIterator
from pathlib import Path

from jarvis.config.tts_config import TtsConfig
from jarvis.contracts import PlaybackChanged, PlaybackCut, SpokenClause, SpokenResult, TypedMode
from jarvis.speech.speech_router import SpeechRouter
from jarvis.speech.text_speech_output import TextSpeechOutput
from tests.speech.fakes import RecordingBus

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


class AudioOutput:
    """Speech output stand-in that records the clauses it plays."""

    def __init__(self):
        self.played: list[str] = []
        self.clause: str | None = None
        self.open = False
        self.started = False
        self.unplayed = 0.0
        self.kept: list[str] = []

    async def keep(self, text: str) -> None:
        """Records `text` as kept."""
        self.kept.append(text)

    def unplayed_s(self) -> float:
        """Returns the unplayed seconds the test sets."""
        return self.unplayed

    async def say(self, clauses: AsyncIterator[SpokenClause], utterance_id: str) -> SpokenResult:
        """Records each clause as played."""
        async for clause in clauses:
            self.played.append(clause.text)
        return SpokenResult(
            utterance_id=utterance_id,
            text_spoken=" ".join(self.played),
            first_audio_ts=0.0,
            finished_ts=0.0,
            was_stopped=False,
            cut=None,
        )

    def stop(self) -> PlaybackCut | None:
        """Returns no cut."""
        return None

    def is_playing(self) -> bool:
        """Returns False."""
        return False

    def speaking(self) -> bool:
        """Returns `open`."""
        return self.open

    def audio_started(self) -> bool:
        """Returns `started`."""
        return self.started


async def clauses(*texts: str) -> AsyncIterator[SpokenClause]:
    for text in texts:
        yield SpokenClause(text=text)


def rig(mode: TypedMode) -> tuple[SpeechRouter, AudioOutput, RecordingBus]:
    bus = RecordingBus()
    audio = AudioOutput()
    return SpeechRouter(audio, TextSpeechOutput(bus), mode), audio, bus


def written(bus: RecordingBus) -> list[str]:
    return [clause.text for clause in bus.clauses()]


async def test_a_clip_is_kept_in_the_speech_output_only():
    out, audio, _ = rig(TypedMode())
    await out.keep("On it.")
    assert audio.kept == ["On it."]


async def test_a_typed_turn_is_answered_in_text_and_the_engine_stays_silent():
    mode = TypedMode()
    out, audio, bus = rig(mode)
    mode.on = True
    result = await out.say(clauses("First line.", "The answer."), "U-1")
    assert written(bus) == ["First line.", "The answer."]
    assert audio.played == []
    assert result.text_spoken == "First line. The answer."
    assert [e.typed for e in bus.events if isinstance(e, PlaybackChanged)] == [True, True]


async def test_a_spoken_turn_after_a_typed_one_is_answered_aloud():
    mode = TypedMode()
    out, audio, bus = rig(mode)
    mode.on = True
    await out.say(clauses("Written."), "U-1")
    mode.on = False
    await out.say(clauses("Spoken now."), "U-2")
    assert written(bus) == ["Written."]
    assert audio.played == ["Spoken now."]


async def test_a_task_result_after_a_typed_turn_is_shown_as_text():
    mode = TypedMode()
    out, audio, bus = rig(mode)
    mode.on = True
    await out.say(clauses("The page is saved."), "U-2")
    assert written(bus) == ["The page is saved."]
    assert audio.played == []


async def test_a_typed_reply_shows_each_clause_in_the_live_area_and_leaves_the_microphone_open():
    mode = TypedMode()
    out, _, bus = rig(mode)
    mode.on = True
    await out.say(clauses("One.", "Two."), "U-1")
    assert [(c.utterance_id, c.text, c.seconds) for c in bus.clauses()] == [
        ("U-1", "One.", 0.0),
        ("U-1", "Two.", 0.0),
    ]
    assert not out.is_playing()


async def test_speaking_reads_the_speech_output():
    mode = TypedMode()
    out, audio, _ = rig(mode)
    assert out.speaking() is False
    audio.open = True
    assert out.speaking() is True


async def test_audio_started_reads_the_speech_output():
    mode = TypedMode()
    out, audio, _ = rig(mode)
    assert out.audio_started() is False
    audio.started = True
    assert out.audio_started() is True


async def test_unplayed_s_reads_the_speech_output():
    out, audio, _ = rig(TypedMode())
    audio.unplayed = 12.5
    assert out.unplayed_s() == 12.5
