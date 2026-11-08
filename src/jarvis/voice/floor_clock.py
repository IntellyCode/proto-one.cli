from collections.abc import Callable

from jarvis.config.voice_config import VoiceConfig


class FloorClock:
    """Jarvis's silence during one reply, and when a held line may break it.

    `watch()` samples `playing()`, and every sample that finds Jarvis playing moves the last
    sound to that time; the reply's start counts as a sound. A held line may play once nothing
    plays, the silence since the last sound reaches `aside_gap_s`, and at least `min_gap_s` has
    passed since the previous line began. A request for more time is due from `wait_after_s`
    after the reply's start. Times come from one monotonic clock.
    """

    def __init__(self, config: VoiceConfig, playing: Callable[[], bool], start: float):
        self._config = config
        self._playing = playing
        self._start = start
        self._last_sound = start
        self._last_line: float | None = None

    def watch(self, now: float):
        """Samples the speaker at `now`."""
        if self._playing():
            self._last_sound = now

    def releases(self, now: float, first: bool = False) -> bool:
        """Returns whether a held line may play at `now`.

        `first` releases the turn's first line as soon as nothing plays; every later line waits
        `aside_gap_s` and `min_gap_s`.
        """
        config = self._config
        if first:
            return not self._playing() and self._last_line is None
        return (
            not self._playing()
            and now - self._last_sound >= config.aside_gap_s
            and (self._last_line is None or now - self._last_line >= config.min_gap_s)
        )

    def spoke(self, now: float):
        """Records a line released at `now`."""
        self._last_line = self._last_sound = now

    def wait_due(self, now: float) -> bool:
        """Returns whether a request for more time is due at `now`."""
        return now - self._start >= self._config.wait_after_s
