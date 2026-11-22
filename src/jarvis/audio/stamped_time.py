from dataclasses import dataclass


@dataclass(frozen=True)
class StampedTime:
    """The wall-clock time of a delivered block's first sample, in the callback's `time` slot."""

    ts: float
