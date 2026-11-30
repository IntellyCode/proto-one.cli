from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, model_validator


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
    before the roll. `wake_sound` is the absolute path of the on cue, which plays at
    `wake_sound_gain_db` decibels when the owner's name or mute key opens the closed gate and
    when transcription starts; null switches both cues off. `off_sound` is the off cue, which
    plays when the mute key closes the gate and when transcription ends at the owner's key:
    `derived` makes it the on cue a minor third lower at every start, and an absolute path plays
    that file. `transcription_sound` false makes a recording's start and end play no cue.
    `wake` sets the rule that
    judges the name: `general` accepts a comma after the name, or a sentence mark after it with
    a comma or sentence mark before it (the start of the text counts as a sentence mark);
    `strict` accepts a comma after the name. `wake_model` `classifier` hands a muted name to the
    address classifier (models/address_classifier.npz) at `wake_threshold`, and the punctuation
    rule judges when the weights are absent; `comma` keeps the punctuation rule.
    """

    idle_s: int
    name: str
    wake: Literal["general", "strict"]
    wake_model: Literal["classifier", "comma"]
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

    @model_validator(mode="after")
    def _absolute_sound(self) -> Self:
        for key, sound in (("wake_sound", self.wake_sound), ("off_sound", self.off_sound)):
            if not isinstance(sound, Path):
                continue
            if not sound.is_absolute():
                raise ValueError(f"listen.{key} needs an absolute path, got {sound}")
            if not sound.is_file():
                raise ValueError(f"listen.{key} needs an existing file, got {sound}")
        return self

    @model_validator(mode="after")
    def _windows(self) -> Self:
        if not (self.wake_back_s < self.wake_window_s and self.wake_back_s < self.muted_window_s):
            raise ValueError(
                "listen needs wake_back_s < wake_window_s and wake_back_s < muted_window_s, got "
                f"{self.wake_back_s}, {self.wake_window_s}, {self.muted_window_s}"
            )
        return self
