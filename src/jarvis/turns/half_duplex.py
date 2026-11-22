from jarvis.config.audio_config import AudioConfig
from jarvis.contracts import SpeechInputPort, SpeechOutputPort


class HalfDuplex:
    """The microphone side of playback.

    The microphone is guarded while a lane plays and for `mute_tail_ms` after playback ends.
    Guarded, it hears the echo-cancelled stream while `echo_cancel` is set, where a voice above
    the foreground gate for `barge_in_ms` stops Jarvis; with `echo_cancel` unset it is muted.
    """

    def __init__(
        self,
        config: AudioConfig,
        speech_in: SpeechInputPort | None,
        speech_out: SpeechOutputPort,
    ):
        self._config = config
        self._speech_in = speech_in
        self._speech_out = speech_out
        self._played_ts: float | None = None
        self._guarded = False

    def update(self, now: float):
        """Guards the microphone while playback is on or within `mute_tail_ms` of its end."""
        if self._speech_in is None:
            return
        if self._speech_out.is_playing():
            self._played_ts = now
        guarded = (
            self._played_ts is not None
            and (now - self._played_ts) * 1000 < self._config.mute_tail_ms
        )
        if guarded == self._guarded:
            return
        self._guarded = guarded
        if self._config.echo_cancel:
            self._speech_in.set_echo_listening(guarded)
        else:
            self._speech_in.set_muted(guarded)
