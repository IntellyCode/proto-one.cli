from pydantic import BaseModel, PositiveInt


class AudioConfig(BaseModel):
    """Microphone, voice-activity, speech-to-text and barge-in settings.

    An unset `input_device` uses the system default input. A heard word with a token confidence
    below `unsure_confidence` is flagged to the mind as heard poorly. With `echo_cancel` on,
    Jarvis removes its own voice from the microphone with AEC3, from the exact samples it plays,
    on any input and output device; while Jarvis speaks, speech on the cleaned stream that passes
    the foreground gate for `barge_in_ms` milliseconds stops him; with
    `echo_dump` on, the microphone, the reference and the cleaned audio of each playback span go
    to `data/echo_dumps/`, newest `echo_dump_keep` folders kept.
    With `utterance_dump` on, each utterance's audio, its speech edges, its partial transcripts
    and its final text go to `data/utterance_dumps/`, newest `utterance_dump_keep` folders kept.
    `stream_latency` is the `latency` of the duplex stream: `low`, `high` or seconds; unset keeps
    PortAudio's default.
    `noise_suppression` switches the canceller's noise suppression on.
    The foreground gate admits speech that stands above the room's background, the
    `floor_percentile` of the block levels of the last `floor_window_s` seconds, by
    `foreground_margin_db`, at a level of `min_speech_dbfs` or more; a span's level is the
    `segment_level_percentile` of its block levels. It judges speech over playback and the
    sentence of a name hit.
    """

    input_device: int | str | None
    vad_start: float
    vad_stop: float
    pre_roll_ms: int
    stt_engine: str
    stt_chunk_s: float
    stt_context: tuple[int, int]
    final_window_s: float
    final_overlap_s: float
    partial_tail_words: int
    mute_tail_ms: int
    echo_cancel: bool
    echo_dump: bool
    echo_dump_keep: PositiveInt
    utterance_dump: bool
    utterance_dump_keep: PositiveInt
    noise_suppression: bool
    stream_latency: str | float | None
    floor_window_s: float
    floor_percentile: float
    segment_level_percentile: float
    foreground_margin_db: float
    min_speech_dbfs: float
    barge_in_ms: PositiveInt
    unsure_confidence: float
