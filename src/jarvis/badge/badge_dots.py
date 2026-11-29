import math

from pydantic import BaseModel

DOTS = 3
DOT_D = 4.0
SPACING = 8.0
TALL = 12.0
WEIGHTS = (0.75, 1.0, 0.75)
SETTLE_S = 0.45
WAVE_HZ = 1.6
WOBBLE_HZ = 1.7


class Dot(BaseModel):
    """One dot of the badge: its offset from the centre, its height and its opacity."""

    dx: float
    height: float
    alpha: float


class BadgeDots:
    """The three brass dots of the recording badge, as plain geometry over time.

    `recording` stretches each dot into a short bar with the smoothed microphone `level` (0 to
    1), the middle dot most, with a slow sway while sound arrives; silence leaves three still,
    dimmed dots. `finishing` runs a light from left to right across the dots while the last pass
    transcribes. `pasted` gathers the dots into the centre and fades them over `SETTLE_S`
    seconds, `progress` 0 to 1. Heights run from `DOT_D` to `DOT_D + TALL` points.
    """

    def recording(self, level: float, t: float) -> list[Dot]:
        """Returns the dots for a recording at `level`, `t` seconds into it."""
        level = min(1.0, max(0.0, level))
        dots = []
        for i, weight in enumerate(WEIGHTS):
            sway = 0.15 * math.sin(2 * math.pi * (WOBBLE_HZ * t + i / DOTS)) * level
            stretch = min(1.0, max(0.0, level * weight + sway))
            dots.append(
                Dot(
                    dx=(i - 1) * SPACING,
                    height=DOT_D + TALL * stretch,
                    alpha=0.55 + 0.45 * min(1.0, level * 2),
                )
            )
        return dots

    def finishing(self, t: float) -> list[Dot]:
        """Returns the dots `t` seconds into the last pass."""
        return [
            Dot(
                dx=(i - 1) * SPACING,
                height=DOT_D,
                alpha=0.35 + 0.65 * max(0.0, math.cos(2 * math.pi * (WAVE_HZ * t - i / DOTS))) ** 2,
            )
            for i in range(DOTS)
        ]

    def pasted(self, progress: float) -> list[Dot]:
        """Returns the dots `progress` of the way through the settle after the paste."""
        p = min(1.0, max(0.0, progress))
        alpha = 1.0 if p < 0.6 else (1.0 - p) / 0.4
        return [
            Dot(
                dx=(i - 1) * SPACING * (1.0 - p),
                height=DOT_D + 2.0 * math.sin(math.pi * p),
                alpha=alpha,
            )
            for i in range(DOTS)
        ]
