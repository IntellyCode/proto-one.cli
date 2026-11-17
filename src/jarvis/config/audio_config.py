from typing import Literal

from pydantic import BaseModel, PositiveFloat


class AudioConfig(BaseModel):
    """Microphone, voice-activity, speech-to-text and barge-in settings.

    An unset `input_device` uses the system default input. A heard word with a token confidence
    below `unsure_confidence` is flagged to the mind as heard poorly. With `echo_cancel` on,
    voice processing runs capture and playback on one engine on the system default devices, and
    while Jarvis speaks only the name interrupts. `ducking` is the level voice processing ducks
    other audio to, and `advanced_ducking` ducks other audio only while voice is present, and
    `agc` sets voice processing's automatic gain control. The first buffer of the microphone tap
    arrives within `tap_timeout_s` seconds of the tap's start, and a tap silent for that long
    rebuilds the engine. With `foreground_gate` on, speech
    becomes an utterance when it stands above the room's background, the
    `floor_percentile` of the block levels of the last `floor_window_s` seconds, by
    `foreground_margin_db`, or by `owner_margin_db` in the owner's voice, at a level of
    `min_speech_dbfs` or more; a segment's level is the `segment_level_percentile` of its block
    levels, and the decision falls at the segment's end or after `foreground_decide_ms` of
    speech.
    """

    input_device: int | str | None
    vad_start: float
    vad_stop: float
    vad_barge_in: float
    pre_roll_ms: int
    stt_engine: str
    stt_chunk_s: float
    stt_context: tuple[int, int]
    final_window_s: float
    final_overlap_s: float
    partial_tail_words: int
    mute_tail_ms: int
    voice_barge_in: bool
    echo_cancel: bool
    ducking: Literal["min", "mid", "max", "default"]
    advanced_ducking: bool
    agc: bool
    tap_timeout_s: PositiveFloat
    foreground_gate: bool
    floor_window_s: float
    floor_percentile: float
    segment_level_percentile: float
    foreground_margin_db: float
    owner_margin_db: float
    min_speech_dbfs: float
    foreground_decide_ms: int
    barge_in_min_ms: int
    barge_in_min_words: int
    unsure_confidence: float
