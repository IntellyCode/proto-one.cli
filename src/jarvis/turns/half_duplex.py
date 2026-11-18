from jarvis.config.audio_config import AudioConfig
from jarvis.contracts import SpeechInputPort, SpeechOutputPort, VadFrame
from jarvis.turns.barge_in_detector import BargeInDetector


class HalfDuplex:
    """The microphone side of playback.

    The microphone is guarded while a lane plays and for `mute_tail_ms` after playback ends.
    Guarded, it feeds the name search while `echo_cancel` is set, with the name waking the
    utterance by the comma rule; with `voice_barge_in` set it takes the barge-in mode while the
    barge-in detector reads the VAD frames against the words heard since the last speaking
    state began; with both unset it is muted.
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
        self._detector = BargeInDetector(config)
        self._partial_words: list[str] = []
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
        elif self._config.voice_barge_in:
            self._detector.reset()
            self._speech_in.set_barge_in_mode(guarded)
        else:
            self._speech_in.set_muted(guarded)

    def hear(self, words: list[str]):
        """Keeps the words of the latest partial heard during playback."""
        self._partial_words = words

    def clear(self):
        """Forgets the words heard during playback."""
        self._partial_words = []

    def barged_in(self, frame: VadFrame) -> bool:
        """Feeds `frame` to the detector while guarded in barge-in mode; returns its verdict."""
        if not (self._guarded and self._config.voice_barge_in):
            return False
        clause = self._speech_out.current_clause_text()
        return self._detector.update(frame.prob, frame.ts, self._partial_words, clause)
