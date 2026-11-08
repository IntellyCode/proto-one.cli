from jarvis.config.usage_config import UsageConfig


class MemoryUsageStore:
    """In-memory key-value store backed by a dict."""

    def __init__(self):
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        """Returns the stored value under `key`."""
        return self.values.get(key)

    async def set(self, key: str, value: str):
        """Stores `value` under `key`."""
        self.values[key] = value


class Clock:
    """A settable wall clock: `t` is the time it returns."""

    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        """Returns `t`."""
        return self.t


def usage_config(**update) -> UsageConfig:
    """Returns the usage settings, with test refusal lines and `update` applied."""
    fields = {
        "pause_line_until": "Usage is spent, {owner}. I start again after {when}.",
        "pause_line_unknown": "Usage is spent, {owner}. I keep checking.",
        "probe_min_interval_s": 600,
        "probe_max_interval_s": 3600,
        "probe_grace_s": 60.0,
        "probe_timeout_s": 120.0,
        "probe_budget_usd": 0.01,
    }
    return UsageConfig(**{**fields, **update})
