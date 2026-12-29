from typing import Literal

from jarvis.config.turns_config import TurnsConfig

SETTLE_S = 0.5
"""The wait after a short sound stops, in seconds, for the transcript of its last words."""


class BackchannelGuard:
    """The timing of speech that starts while Jarvis holds the turn and nothing plays.

    The speech runs from its first onset; a later start before the verdict continues it. Stopped,
    it is `complete` once `SETTLE_S` seconds have passed since the stop, which leaves time
    for the transcript of its last words. Until then it is `speech` once it has run
    `backchannel_ms`. `heard` holds the text of its latest partial transcript.
    """

    def __init__(self, config: TurnsConfig):
        self._max_s = config.backchannel_ms / 1000
        self._settle_s = SETTLE_S
        self.onset_ts: float | None = None
        self.offset_ts: float | None = None
        self._heard = ""

    @property
    def pending(self) -> bool:
        """Whether speech awaits its verdict."""
        return self.onset_ts is not None

    @property
    def heard(self) -> str:
        """The text of the latest partial transcript of the speech, empty while none came."""
        return self._heard

    def started(self, onset_ts: float):
        """Records a speech start at `onset_ts`; a pending speech continues."""
        if self.onset_ts is None:
            self.onset_ts = onset_ts
        self.offset_ts = None

    def stopped(self, offset_ts: float):
        """Records the speech stop at `offset_ts`."""
        self.offset_ts = offset_ts

    def hear(self, text: str):
        """Keeps `text`, the latest partial transcript of the speech."""
        self._heard = text

    def verdict(self, now: float) -> Literal["complete", "speech"] | None:
        """Returns the verdict at `now`, or None while it is open."""
        if self.onset_ts is None:
            return None
        if self.offset_ts is not None and now - self.offset_ts >= self._settle_s:
            return "complete"
        end = now if self.offset_ts is None else self.offset_ts
        if end - self.onset_ts >= self._max_s:
            return "speech"
        return None

    def clear(self):
        """Forgets the speech."""
        self.onset_ts = None
        self.offset_ts = None
        self._heard = ""
