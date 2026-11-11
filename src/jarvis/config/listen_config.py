from pydantic import BaseModel


class ListenConfig(BaseModel):
    """Listening by name: the idle deadline and the name gate.

    The gate closes `idle_s` seconds after the last user turn's end. A partial's words are
    corrected through the lexicon and hold `name` when a one- or two-word window spells it, at
    a token confidence of at least `name_confidence`. A hit starts its sentence at the first
    word after a sentence mark or `sentence_gap_ms` of silence, at most `wake_back_s` before the
    name; the kept audio starts `wake_preroll_ms` earlier, inside a `wake_window_s` ring. The
    muted transcription of a speech segment starts `preroll_s` before the VAD onset and holds
    pauses shorter than `muted_pause_s` inside the same segment.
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
