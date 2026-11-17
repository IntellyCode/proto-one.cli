from jarvis.audio.streaming_transcriber import MIN_SILENCE_S


class SilenceLog:
    """The non-speech stretches of one segment that last at least `MIN_SILENCE_S`.

    `start` holds the stop edge of the stretch in progress, and `stretches` the closed ones as
    `(start_ts, end_ts)` pairs.
    """

    def __init__(self):
        self.stretches: list[tuple[float, float]] = []
        self.start: float | None = None

    def close(self, end_ts: float):
        """Ends the open stretch at `end_ts` and keeps it when it lasts at least `MIN_SILENCE_S`."""
        if self.start is not None and end_ts - self.start >= MIN_SILENCE_S:
            self.stretches.append((self.start, end_ts))
        self.start = None

    def to(self, end_ts: float) -> list[tuple[float, float]]:
        """Returns the stretches, closing an open stretch at `end_ts`."""
        self.close(end_ts)
        return list(self.stretches)

    def clear(self):
        """Drops the stretches and any open stretch."""
        self.stretches = []
        self.start = None
