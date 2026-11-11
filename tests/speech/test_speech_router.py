from collections.abc import AsyncIterator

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
)


class AudioOutput:
    """Speech output stand-in that records the clauses it plays."""

    def __init__(self):
        self.played: list[str] = []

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

    def current_clause_text(self) -> str | None:
        """Returns None."""
        return None


async def clauses(*texts: str) -> AsyncIterator[SpokenClause]:
    for text in texts:
        yield SpokenClause(text=text, lane="answer")


def rig(mode: TypedMode) -> tuple[SpeechRouter, AudioOutput, list[str], RecordingBus]:
    bus = RecordingBus()
    written: list[str] = []
    audio = AudioOutput()
    text = TextSpeechOutput(written.append, TTS, bus)
    return SpeechRouter(audio, text, mode), audio, written, bus


async def test_a_typed_reply_is_written_without_playback_and_a_spoken_reply_plays():
    mode = TypedMode()
    out, audio, written, bus = rig(mode)
    mode.on = True
    result = await out.say(clauses("First line.", "The answer."), "U-1")
    assert written == ["First line.", "The answer."]
    assert audio.played == []
    assert result.text_spoken == "First line. The answer."
    assert [e.typed for e in bus.events if isinstance(e, PlaybackChanged)] == [True, True]
    mode.on = False
    await out.say(clauses("Spoken now."), "U-2")
    assert audio.played == ["Spoken now."]
    assert written == ["First line.", "The answer."]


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
