from typing import Literal

EDGE_FRAMES = 2


class VadHysteresis:
    """Turns per-frame speech probabilities into speech start and stop edges.

    `start` fires after `start_frames` consecutive frames (two by default) at or above
    `start_threshold`; `stop` fires after two consecutive frames below `stop_threshold`.
    `edge_ts` holds the time of the first frame of the run that fired the latest edge.
    """

    def __init__(self, start_threshold: float, stop_threshold: float):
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
        return "start" if self.speaking else "stop"

    def reset(self):
        """Returns to the silent state."""
        self.speaking = False
        self._run = 0
        self._run_ts = 0.0
