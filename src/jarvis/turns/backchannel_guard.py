from typing import Literal

from jarvis.config.turns_config import TurnsConfig
from jarvis.config.words_config import WordsConfig
from jarvis.turns.barge_in_detector import words


class BackchannelGuard:
    """The verdict on speech that starts while Jarvis holds the turn and nothing plays.

    The speech runs from its first onset; a later start before the verdict continues it. It is
    `speech` once it has run `backchannel_ms` without stopping, or once a word outside
    `words.acknowledgment` is heard. Stopped within `backchannel_ms`, with every word heard in
    `words.acknowledgment`, it is a `backchannel` once `backchannel_settle_ms` have passed since
    the stop, which leaves time for the transcript of its last words.
    """

    def __init__(self, config: TurnsConfig, words: WordsConfig):
        self._max_s = config.backchannel_ms / 1000
        self._settle_s = config.backchannel_settle_ms / 1000
        self._words = frozenset(words.acknowledgment)
        self.onset_ts: float | None = None
        self.offset_ts: float | None = None
        self._heard: list[str] = []

    @property
    def pending(self) -> bool:
        """Whether speech awaits its verdict."""
        return self.onset_ts is not None

    def started(self, onset_ts: float):
        """Records a speech start at `onset_ts`; a pending speech continues."""
        if self.onset_ts is None:
            self.onset_ts = onset_ts
        self.offset_ts = None

    def stopped(self, offset_ts: float):
        """Records the speech stop at `offset_ts`."""
        self.offset_ts = offset_ts

    def hear(self, text: str):
        """Keeps the words of the latest partial transcript of the speech."""
        self._heard = words(text)

    def verdict(self, now: float) -> Literal["backchannel", "speech"] | None:
        """Returns the verdict at `now`, or None while it is open."""
        if self.onset_ts is None:
            return None
        end = now if self.offset_ts is None else self.offset_ts
        if end - self.onset_ts >= self._max_s or any(w not in self._words for w in self._heard):
            return "speech"
        if self.offset_ts is not None and now - self.offset_ts >= self._settle_s:
            return "backchannel"
        return None

    def clear(self):
        """Forgets the speech."""
        self.onset_ts = None
        self.offset_ts = None
        self._heard = []
