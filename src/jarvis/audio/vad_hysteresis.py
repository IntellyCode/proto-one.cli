from typing import Literal

from loguru import logger

EDGE_FRAMES = 2
VAD_START = 0.7
"""The speech probability of the Silero model at which speech starts."""

VAD_STOP = 0.5
"""The speech probability below which speech stops."""


class VadHysteresis:
    """Turns per-frame speech probabilities into speech start and stop edges.

    `start` fires after `start_frames` consecutive frames (two by default) at or above
    `start_threshold`; `stop` fires after two consecutive frames below `stop_threshold`.
    `edge_ts` holds the time of the first frame of the run that fired the latest edge. While
    silent, frames at or above `stop_threshold` form a candidate; the highest probability of the
    candidate is logged at DEBUG when the start edge opens it and when it ends without opening.
    """

    def __init__(self, start_threshold: float = VAD_START, stop_threshold: float = VAD_STOP):
        self.start_threshold = start_threshold
        self.stop_threshold = stop_threshold
        self.start_frames = EDGE_FRAMES
        self.edge_ts = 0.0
        self.reset()

    def update(self, prob: float, ts: float) -> Literal["start", "stop"] | None:
        """Advances the state by one frame and returns the edge it fires, if any."""
        if self.speaking:
            towards_edge = prob < self.stop_threshold
        else:
            towards_edge = prob >= self.start_threshold
            self._track_candidate(prob)
        if not towards_edge:
            self._run = 0
            return None
        if self._run == 0:
            self._run_ts = ts
        self._run += 1
        if self._run < (EDGE_FRAMES if self.speaking else self.start_frames):
            return None
        self._run = 0
        self.speaking = not self.speaking
        self.edge_ts = self._run_ts
        if self.speaking:
            self._opened_ts = self._run_ts
            logger.debug(
                "VAD onset opened: peak={:.2f} start_threshold={:.2f}",
                self._peak,
                self.start_threshold,
            )
            self._peak = 0.0
        else:
            logger.debug(
                "VAD stop edge: speech_s={:.2f} vad_stop={:.2f}",
                self._run_ts - self._opened_ts,
                self.stop_threshold,
            )
        return "start" if self.speaking else "stop"

    def _track_candidate(self, prob: float):
        if prob >= self.stop_threshold:
            self._peak = max(self._peak, prob)
        elif self._peak > 0.0:
            logger.debug(
                "VAD onset abandoned: peak={:.2f} start_threshold={:.2f}",
                self._peak,
                self.start_threshold,
            )
            self._peak = 0.0

    def reset(self):
        """Returns to the silent state."""
        self.speaking = False
        self._run = 0
        self._run_ts = 0.0
        self._opened_ts = 0.0
        self._peak = 0.0
