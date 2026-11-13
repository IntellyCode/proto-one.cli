import time

import cv2
import numpy as np
from loguru import logger

WIDTH, HEIGHT = 640, 480
OPEN_ATTEMPTS = 15
RETRY_S = 2.0


class Camera:
    """AVFoundation camera capturing 1280x720 RGB frames and their 640x480 letterboxed copies.

    Frames stay in memory.
    """

    def __init__(self, index: int) -> None:
        self._index = index
        self._capture: cv2.VideoCapture | None = None

    def open(self) -> None:
        """Opens the camera, retrying every 2 s for 30 s while the macOS permission prompt is open.

        Raises:
            RuntimeError: The camera stays closed after the last attempt.
        """
        for attempt in range(1, OPEN_ATTEMPTS + 1):
            capture = cv2.VideoCapture(self._index, cv2.CAP_AVFOUNDATION)
            if capture.isOpened():
                break
            capture.release()
            logger.info("Camera {} closed on attempt {}; retrying", self._index, attempt)
            time.sleep(RETRY_S)
        else:
            raise RuntimeError(f"Camera {self._index} did not open")
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        capture.set(cv2.CAP_PROP_FPS, 30)
        self._capture = capture
        logger.info("Camera {} open", self._index)

    def read(self) -> tuple[np.ndarray, np.ndarray, float] | None:
        """Blocks for the next frame and returns it with its wall-clock time.

        Returns:
            `(working, full, ts)`: the 640x480 letterboxed RGB working frame, the RGB frame at
            capture resolution, and the capture time; None when the camera delivers no frame.
        """
        ok, bgr = self._capture.read()
        if not ok:
            return None
        ts = time.time()
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        scale = min(WIDTH / w, HEIGHT / h)
        size = (round(w * scale), round(h * scale))
        resized = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
        top = (HEIGHT - resized.shape[0]) // 2
        left = (WIDTH - resized.shape[1]) // 2
        bottom = HEIGHT - resized.shape[0] - top
        right = WIDTH - resized.shape[1] - left
        border = cv2.BORDER_CONSTANT
        working = cv2.copyMakeBorder(resized, top, bottom, left, right, border, value=0)
        return working, rgb, ts

    def close(self) -> None:
        """Releases the camera when it is open; a second call finds it released."""
        if self._capture is not None:
            self._capture.release()
            self._capture = None
