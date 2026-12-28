from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, field_validator, model_validator


class ListenConfig(BaseModel):
    """Listening by name: the idle deadline and the name gate.

    The gate closes `idle_s` seconds after the last user turn's end. A partial's words are
    corrected through the lexicon and hold `name` when a one- or two-word window spells it, at a
    token confidence of at least `name_confidence`. A hit starts its sentence at the first word
    after a sentence mark or `sentence_gap_ms` of silence, at most `wake_back_s` before the
    name; the kept audio starts `wake_preroll_ms` earlier, inside a `wake_window_s` ring. The
    muted transcription of a speech segment starts `preroll_s` before the VAD onset and holds
    pauses shorter than `muted_pause_s` inside the same segment. A muted segment that runs
    `muted_window_s` seconds rolls over into a new transcription that starts `wake_back_s`
    before the roll. `wake_sound` is the absolute path of the on cue, `~` expanded, which plays
    at `wake_sound_gain_db` decibels when the owner's name or mute key opens the closed gate and
    when transcription starts; null switches both cues off, and a path to a missing file plays
    nothing with a warning at start. `off_sound` is the off cue, which
    plays when the mute key closes the gate and when transcription ends at the owner's key:
    `derived` makes it the on cue a minor third lower at every start, and an absolute path plays
    that file. `transcription_sound` false makes a recording's start and end play no cue.
    The address classifier judges whether the words around the name speak to the assistant, for
    a muted name and for a typed line during a reply, and a probability of at least
    `wake_threshold` counts as addressed.
    """

    idle_s: int
    name: str
    wake_threshold: float
    name_confidence: float
    sentence_gap_ms: int
    wake_preroll_ms: int
    wake_window_s: float
    wake_back_s: float
    preroll_s: float
    muted_pause_s: float
    muted_window_s: float
    wake_sound: Path | None
    wake_sound_gain_db: float
    off_sound: Path | Literal["derived"]
    transcription_sound: bool

    @field_validator("wake_sound", mode="after")
    @classmethod
    def _absolute_wake_sound(cls, sound: Path | None) -> Path | None:
        if sound is None:
            return None
        expanded = sound.expanduser()
        if not expanded.is_absolute():
            raise ValueError(f"listen.wake_sound needs an absolute path, got {sound}")
        return expanded

    @model_validator(mode="after")
    def _absolute_off_sound(self) -> Self:
        sound = self.off_sound
        if isinstance(sound, Path):
            if not sound.is_absolute():
                raise ValueError(f"listen.off_sound needs an absolute path, got {sound}")
            if not sound.is_file():
                raise ValueError(f"listen.off_sound needs an existing file, got {sound}")
        return self

    @model_validator(mode="after")
    def _windows(self) -> Self:
        if not (self.wake_back_s < self.wake_window_s and self.wake_back_s < self.muted_window_s):
            raise ValueError(
                "listen needs wake_back_s < wake_window_s and wake_back_s < muted_window_s, got "
                f"{self.wake_back_s}, {self.wake_window_s}, {self.muted_window_s}"
            )
        return self
