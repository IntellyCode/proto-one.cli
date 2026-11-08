import re

from jarvis.config.audio_config import AudioConfig


class BargeInDetector:
    """Voice barge-in during playback.

    Fires once speech at or above `vad_barge_in` has run continuously for `barge_in_min_ms` and
    the partial transcript holds at least `barge_in_min_words` words absent from the clause being
    played. A frame below the threshold restarts the speech run.
    """

    def __init__(self, config: AudioConfig):
        self._threshold = config.vad_barge_in
        self._min_s = config.barge_in_min_ms / 1000
        self._min_words = config.barge_in_min_words
        self._speech_since: float | None = None

    def update(
        self, vad_prob: float, ts: float, partial_words: list[str], clause_text: str | None
    ) -> bool:
        """Feeds one VAD frame and returns whether the user is barging in."""
        if vad_prob < self._threshold:
            self._speech_since = None
            return False
        if self._speech_since is None:
            self._speech_since = ts
        played = set(words(clause_text or ""))
        novel = [word for word in words(" ".join(partial_words)) if word not in played]
        return ts - self._speech_since >= self._min_s and len(novel) >= self._min_words

    def reset(self):
        """Clears the speech run."""
        self._speech_since = None


def words(text: str) -> list[str]:
    """Returns the words of `text`, lowercased, with an apostrophe kept inside a word."""
    return re.findall(r"[\w']+", text.lower())
