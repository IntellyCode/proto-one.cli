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
        self.progress: tuple[str, float] | None = None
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

    async def say(
        self, clauses: AsyncIterator[SpokenClause], utterance_id: str
    ) -> SpokenResult:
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

    def current_clause_text(self) -> str | None:
        """Returns None."""
        return None

    def current_clause_progress(self) -> tuple[str, float] | None:
        """Returns the configured progress."""
        return self.progress


async def clauses(*texts: str) -> AsyncIterator[SpokenClause]:
    for text in texts:
        yield SpokenClause(text=text, lane="answer")


def rig(mode: TypedMode) -> tuple[SpeechRouter, AudioOutput, list[str], RecordingBus]:
    bus = RecordingBus()
    written: list[str] = []
    audio = AudioOutput()
    text = TextSpeechOutput(written.append, TTS, bus)
    return SpeechRouter(audio, text, mode), audio, written, bus


async def test_a_clip_is_kept_in_the_speech_output_only():
    out, audio, _, _ = rig(TypedMode())
    await out.keep("On it.")
    assert audio.kept == ["On it."]


async def test_a_typed_turn_is_answered_in_text_and_the_engine_stays_silent():
    mode = TypedMode()
    out, audio, written, bus = rig(mode)
    mode.on = True
    result = await out.say(clauses("First line.", "The answer."), "U-1")
    assert written == ["First line. The answer."]
    assert audio.played == []
    assert result.text_spoken == "First line. The answer."
    assert [e.typed for e in bus.events if isinstance(e, PlaybackChanged)] == [True, True]


async def test_a_spoken_turn_after_a_typed_one_is_answered_aloud():
    mode = TypedMode()
    out, audio, written, _ = rig(mode)
    mode.on = True
    await out.say(clauses("Written."), "U-1")
    mode.on = False
    await out.say(clauses("Spoken now."), "U-2")
    assert written == ["Written."]
    assert audio.played == ["Spoken now."]


async def test_a_task_result_after_a_typed_turn_is_shown_as_text():
    mode = TypedMode()
    out, audio, written, bus = rig(mode)
    mode.on = True
    await out.say(clauses("The page is saved."), "U-2")
    assert written == ["The page is saved."]
    assert audio.played == []
    assert [clause.text for clause in bus.clauses()] == ["The page is saved."]


async def test_progress_follows_the_active_output():
    mode = TypedMode()
    speech, text = AudioOutput(), AudioOutput()
    out = SpeechRouter(speech, text, mode)
    text.progress = ("A written clause.", 0.7)
    assert out.current_clause_progress() == ("A written clause.", 0.7)
    speech.progress = ("A spoken clause.", 0.4)
    assert out.current_clause_progress() == ("A spoken clause.", 0.4)


async def test_a_typed_reply_shows_each_clause_in_the_live_area_and_leaves_the_microphone_open():
    mode = TypedMode()
    out, _, _, bus = rig(mode)
    mode.on = True
    await out.say(clauses("One.", "Two."), "U-1")
    assert [(c.utterance_id, c.text, c.seconds) for c in bus.clauses()] == [
        ("U-1", "One.", None),
        ("U-1", "Two.", None),
    ]
    assert not out.is_playing()


async def test_speaking_reads_the_speech_output():
    mode = TypedMode()
    out, audio, _, _ = rig(mode)
    assert out.speaking() is False
    audio.open = True
    assert out.speaking() is True


async def test_audio_started_reads_the_speech_output():
    mode = TypedMode()
    out, audio, _, _ = rig(mode)
    assert out.audio_started() is False
    audio.started = True
    assert out.audio_started() is True


async def test_unplayed_s_reads_the_speech_output():
    out, audio, _, _ = rig(TypedMode())
    audio.unplayed = 12.5
    assert out.unplayed_s() == 12.5
