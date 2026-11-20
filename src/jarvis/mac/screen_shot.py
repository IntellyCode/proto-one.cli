import asyncio
import base64
import math
import tempfile
from pathlib import Path
from typing import Any, Literal

import cv2
from loguru import logger

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner
from jarvis.mac.window_info import WindowInfo

MAX_EDGE = 1568
MAX_PIXELS = 1_150_000
QUALITY = 80
MAX_DISPLAYS = 16
SCREEN_ACCESS = (
    "Screen Recording is off for the terminal app that runs the assistant; the owner turns "
    "it on in System Settings, Privacy & Security, Screen & System Audio Recording, and "
    "reopens that app."
)
ASLEEP = "The display is asleep, so the screen holds nothing to see until it wakes."
CAPTURE_FAILED = "The capture failed ({reason}); look_at_screen again to retry."
EMPTY = "The capture came back empty."
TIMED_OUT = "The screen capture ran past its time limit."


class ScreenShot:
    """Captures the front window, or the display it sits on, with `screencapture`.

    The capture is returned as a base64 JPEG of at most 1568 pixels on the long edge and 1.15
    megapixels, with its width and height in pixels. A missing Screen Recording grant raises
    `AccessError` naming the pane; a sleeping display, an empty capture and a capture past its
    time limit raise `RuntimeError`. `quartz` is the Quartz framework module, holding the display
    functions.
    """

    def __init__(self, runner: OsaRunner, quartz: Any):
        self._runner = runner
        self._quartz = quartz

    async def take(
        self, window: WindowInfo | None, scope: Literal["window", "screen"]
    ) -> tuple[str, int, int]:
        """Captures `window` or its display and returns the base64 JPEG, width and height.

        `scope` "window" captures the window itself when it holds a window number, and the
        window's display when the window holds none; "screen" captures the display. A capture that
        `screencapture` refuses logs one warning with the window's facts, the display and the exit
        code, and raises `RuntimeError` with a line that asks for a retry. The capture runs into a
        temporary file that is removed after the read.
        """
        quartz = self._quartz
        if not quartz.CGPreflightScreenCaptureAccess():
            raise AccessError(SCREEN_ACCESS)
        display = self._display(window)
        if quartz.CGDisplayIsAsleep(display):
            raise RuntimeError(ASLEEP)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "screen.png"
            if scope == "window" and window is not None and window.window_id is not None:
                command = ("-x", "-o", "-l", str(window.window_id), "-t", "png", str(path))
            else:
                x, y, width, height = self._bounds(display)
                command = ("-x", "-R", f"{x},{y},{width},{height}", "-t", "png", str(path))
            try:
                await self._runner.run("screencapture", *command)
            except TimeoutError as error:
                raise RuntimeError(TIMED_OUT) from error
            except OsaError as error:
                logger.warning(
                    "Screen capture failed: window {} of {} (pid {}) «{}», layer {}, sharing {}, "
                    "on screen {}, bounds {}, display {}, screencapture exit {}: {}",
                    *self._facts(window),
                    display,
                    error.returncode,
                    error,
                )
                raise RuntimeError(CAPTURE_FAILED.format(reason=error)) from error
            return await asyncio.to_thread(self._encode, path)

    def _facts(self, window: WindowInfo | None) -> tuple[Any, ...]:
        if window is None:
            return (None, None, None, "", None, None, None, None)
        return (
            window.window_id,
            window.app,
            window.pid,
            window.title,
            window.layer,
            window.sharing,
            window.on_screen,
            window.bounds,
        )

    def _display(self, window: WindowInfo | None) -> int:
        quartz = self._quartz
        if window is None or window.bounds is None:
            return quartz.CGMainDisplayID()
        x, y, width, height = window.bounds
        centre_x = x + width / 2
        centre_y = y + height / 2
        _, ids, count = quartz.CGGetActiveDisplayList(MAX_DISPLAYS, None, None)
        for display in ids[:count]:
            left, top, display_width, display_height = self._bounds(display)
            if (
                left <= centre_x < left + display_width
                and top <= centre_y < top + display_height
            ):
                return display
        return quartz.CGMainDisplayID()

    def _bounds(self, display: int) -> tuple[int, int, int, int]:
        rect = self._quartz.CGDisplayBounds(display)
        return (
            int(rect.origin.x),
            int(rect.origin.y),
            int(rect.size.width),
            int(rect.size.height),
        )

    def _encode(self, path: Path) -> tuple[str, int, int]:
        image = cv2.imread(str(path))
        if image is None:
            raise RuntimeError(EMPTY)
        height, width = image.shape[:2]
        scale = min(
            1.0,
            MAX_EDGE / max(height, width),
            math.sqrt(MAX_PIXELS / (height * width)),
        )
        if scale < 1:
            width = max(1, round(width * scale))
            height = max(1, round(height * scale))
            image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        _, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
        return base64.b64encode(encoded.tobytes()).decode(), width, height
