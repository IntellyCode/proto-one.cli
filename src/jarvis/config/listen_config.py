from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, field_validator, model_validator


class ListenConfig(BaseModel):
    """Listening by name: the idle deadline, the name and the cues.

    The gate closes `idle_s` seconds after the last user turn's end; `name` wakes it.
    `wake_sound` is the absolute path of the on cue, `~` expanded, which plays at
    `wake_sound_gain_db` decibels when the owner's name or mute key opens the closed gate and
    when transcription starts; null switches both cues off, and a path to a missing file plays
    nothing with a warning at start. `off_sound` is the off cue, which plays when the mute key
    closes the gate and when transcription ends at the owner's key: `derived` makes it the on cue
    a minor third lower at every start, and an absolute path plays that file.
    `transcription_sound` false makes a recording's start and end play no cue.
    """

    idle_s: int
    name: str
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
