from loguru import logger

from jarvis.config.audio_config import AudioConfig
from jarvis.contracts import SpeechInputPort, SpeechOutputPort

MUTE_TAIL_MS = 300
"""How long the microphone stays guarded after playback ends, in milliseconds."""


class HalfDuplex:
    """The microphone side of playback.

    The microphone is guarded while a reply plays and for `MUTE_TAIL_MS` after playback ends.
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
        """Guards the microphone while playback is on or within `MUTE_TAIL_MS` of its end."""
        if self._speech_in is None:
            return
        playing = self._speech_out.is_playing()
        if playing:
            self._played_ts = now
        guarded = self._played_ts is not None and (now - self._played_ts) * 1000 < MUTE_TAIL_MS
        if guarded == self._guarded:
            return
        self._guarded = guarded
        since = None if self._played_ts is None else now - self._played_ts
        logger.debug(
            "Half-duplex guard {} now={:.3f} is_playing={} since_played={}",
            "on" if guarded else "off",
            now,
            playing,
            "none" if since is None else f"{since:.3f}",
        )
        if self._config.echo_cancel:
            self._speech_in.set_echo_listening(guarded)
        else:
            self._speech_in.set_muted(guarded)
