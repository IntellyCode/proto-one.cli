from pydantic import BaseModel


class AudioConfig(BaseModel):
    """Microphone, voice-activity, speech-to-text and barge-in settings.

    An unset `input_device` uses the system default input. A heard word with a token confidence
    below `unsure_confidence` is flagged to the mind as heard poorly. With `echo_cancel` on,
    voice processing runs capture and playback on one engine on the system default devices, and
    while Jarvis speaks only the name interrupts.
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
    barge_in_min_ms: int
    barge_in_min_words: int
    unsure_confidence: float
