from jarvis.config.bridge_config import BridgeConfig


class PrefetchPolicy:
    """When a partial transcript starts a new bridge prefetch."""

    def __init__(self, config: BridgeConfig):
        self._min_words = config.min_words
        self._every_s = config.restart_every_s
        self._last_ts: float | None = None
        self._last_text = ""

    def due(self, text: str, now: float, paused: bool) -> bool:
        """Returns whether a prefetch is due for `text` and, when it is, records it.

        A prefetch is due once the partial holds `min_words` words: while the owner speaks, when
        `restart_every_s` has passed since the last one; once the pause is open, whenever the
        text differs from the last prefetched text.
        """
        if len(text.split()) < self._min_words or text == self._last_text:
            return False
        if not paused and self._last_ts is not None and now - self._last_ts < self._every_s:
            return False
        self._last_ts, self._last_text = now, text
        return True
