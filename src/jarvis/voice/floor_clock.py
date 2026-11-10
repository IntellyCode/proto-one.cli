from collections.abc import Callable

from jarvis.config.voice_config import VoiceConfig


class FloorClock:
    """Jarvis's silence during one reply, and when a held line may break it.

    `watch()` samples `playing()`, and every sample that finds Jarvis playing moves the last
    sound to that time; the reply's start counts as a sound. An opening line begins at the
    reply's start and counts as the previous line for `min_gap_s`. The first aside plays when
    nothing plays and at least `min_gap_s` has passed since the previous line began; every later
    aside also waits until the silence since the last sound reaches `aside_gap_s`. A request for
    more time is due from `wait_after_s` after the reply's start. Times come from one monotonic
    clock.
    """

    def __init__(
        self, config: VoiceConfig, playing: Callable[[], bool], start: float, opener: bool
    ):
        self._config = config
        self._playing = playing
        self._start = start
        self._last_sound = start
        self._last_line: float | None = start if opener else None
        self._asides = 0

    def watch(self, now: float):
        """Samples the speaker at `now`."""
        if self._playing():
            self._last_sound = now

    def releases(self, now: float) -> bool:
        """Returns whether a held aside may play at `now`."""
        config = self._config
        return (
            not self._playing()
            and (self._last_line is None or now - self._last_line >= config.min_gap_s)
            and (self._asides == 0 or now - self._last_sound >= config.aside_gap_s)
        )

    def spoke(self, now: float):
        """Records an aside released at `now`."""
        self._last_line = self._last_sound = now
        self._asides += 1

    def wait_due(self, now: float) -> bool:
        """Returns whether a request for more time is due at `now`."""
        return now - self._start >= self._config.wait_after_s
