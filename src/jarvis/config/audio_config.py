from pydantic import BaseModel, PositiveInt


class AudioConfig(BaseModel):
    """Microphone, echo cancellation and barge-in settings.

    An unset `input_device` uses the system default input. With `echo_cancel` on, Jarvis removes
    its own voice from the microphone with AEC3, from the exact samples it plays, on any input
    and output device; while Jarvis speaks, speech on the cleaned stream that passes the
    foreground gate for `barge_in_ms` milliseconds stops him. With `echo_dump` on, the
    microphone, the reference and the cleaned audio of each playback span go to
    `data/echo_dumps/`. With `utterance_dump` on, each utterance's audio, its speech edges, its
    partial transcripts and its final text go to `data/utterance_dumps/`.
    `stream_latency` is the `latency` of the duplex stream: `low`, `high` or seconds; unset keeps
    PortAudio's default. `noise_suppression` switches the canceller's noise suppression on.
    The foreground gate admits speech that stands `foreground_margin_db` above the room's
    background at a level of `min_speech_dbfs` or more. It judges speech over playback and the
    sentence of a name hit.
    """

    input_device: int | str | None
    echo_cancel: bool
    echo_dump: bool
    utterance_dump: bool
    noise_suppression: bool
    stream_latency: str | float | None
    foreground_margin_db: float
    min_speech_dbfs: float
    barge_in_ms: PositiveInt
