from typing import Self

from pydantic import BaseModel, model_validator


class ListenConfig(BaseModel):
    """Listening by name: the idle deadline and the name gate.

    The gate closes `idle_s` seconds after the last user turn's end. A partial's words are
    corrected through the lexicon and hold `name` when a one- or two-word window spells it, at
    a token confidence of at least `name_confidence`. A hit starts its sentence at the first
    word after a sentence mark or `sentence_gap_ms` of silence, at most `wake_back_s` before the
    name; the kept audio starts `wake_preroll_ms` earlier, inside a `wake_window_s` ring. The
    muted transcription of a speech segment starts `preroll_s` before the VAD onset and holds
    pauses shorter than `muted_pause_s` inside the same segment. A muted segment that runs
    `muted_window_s` seconds rolls over into a new transcription that starts `wake_back_s`
    before the roll.
    """

    idle_s: int
    name: str
    name_confidence: float
    sentence_gap_ms: int
    wake_preroll_ms: int
    wake_window_s: float
    wake_back_s: float
    preroll_s: float
    muted_pause_s: float
    muted_window_s: float

    @model_validator(mode="after")
    def _windows(self) -> Self:
        if not (self.wake_back_s < self.wake_window_s and self.wake_back_s < self.muted_window_s):
            raise ValueError(
                "listen needs wake_back_s < wake_window_s and wake_back_s < muted_window_s, got "
                f"{self.wake_back_s}, {self.wake_window_s}, {self.muted_window_s}"
            )
        return self
