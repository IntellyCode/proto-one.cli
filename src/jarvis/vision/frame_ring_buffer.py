from collections import deque

import cv2
import numpy as np

from jarvis.vision.timed_frame import TimedFrame

MAX_SIDE = 768
STORE_INTERVAL_S = 0.25
DEPTH = 20
MAX_FRAMES = 8


class FrameRingBuffer:
    """The last 5 s of camera frames, one every 0.25 s, held in memory only.

    Stored frames are downscaled so their long side is at most 768 px and are read-only. The
    vision thread writes; any thread reads.
    """

    def __init__(self) -> None:
        self._frames: deque[TimedFrame] = deque(maxlen=DEPTH)

    def push(self, rgb: np.ndarray, ts: float) -> None:
        """Stores `rgb` captured at `ts` when 0.25 s have passed since the last stored frame."""
        if self._frames and ts - self._frames[-1].ts < STORE_INTERVAL_S:
            return
        h, w = rgb.shape[:2]
        scale = MAX_SIDE / max(h, w)
        if scale < 1:
            size = (round(w * scale), round(h * scale))
            rgb = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
        else:
            rgb = rgb.copy()
        rgb.flags.writeable = False
        self._frames.append(TimedFrame(ts=ts, rgb=rgb))

    def recent(self, n: int, spacing_s: float) -> list[TimedFrame]:
        """Returns up to `min(n, 8)` stored frames at least `spacing_s` apart, newest last.

        The newest stored frame is always the last one returned.
        """
        picked: list[TimedFrame] = []
        for frame in reversed(tuple(self._frames)):
            if len(picked) == min(n, MAX_FRAMES):
                break
            if not picked or picked[-1].ts - frame.ts >= spacing_s:
                picked.append(frame)
        return picked[::-1]
