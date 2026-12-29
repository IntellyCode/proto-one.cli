import base64
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from loguru import logger

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.mac.screen.screen_shot import TIMED_OUT, ScreenShot
from jarvis.mac.screen.window_info import WindowInfo

MAIN = 1
SECOND = 2
BOUNDS = {MAIN: (0, 0, 1440, 900), SECOND: (1440, 0, 1920, 1080)}


class FakeRunner:
    """Stand-in for `OsaRunner` that records each command and writes a synthetic capture."""

    def __init__(
        self,
        size: tuple[int, int] | None = (800, 600),
        error: Exception | None = None,
        window_error: Exception | None = None,
    ):
        self._size = size
        self._error = error
        self._window_error = window_error
        self.calls = []

    async def run(self, *command: str, timeout_s: float | None = None):
        """Records the call, raises the configured error or writes the synthetic capture."""
        self.calls.append(command)
        if self._window_error is not None and "-l" in command:
            raise self._window_error
        if self._error is not None:
            raise self._error
        if self._size is None:
            return ""
        height, width = self._size
        cv2.imwrite(command[-1], np.zeros((height, width, 3), np.uint8))
        return ""


def quartz(preflight: bool = True, asleep: tuple[int, ...] = ()):
    def bounds(display: int):
        x, y, width, height = BOUNDS[display]
        return SimpleNamespace(
            origin=SimpleNamespace(x=x, y=y),
            size=SimpleNamespace(width=width, height=height),
        )

    return SimpleNamespace(
        CGPreflightScreenCaptureAccess=lambda: preflight,
        CGMainDisplayID=lambda: MAIN,
        CGDisplayIsAsleep=lambda display: display in asleep,
        CGGetActiveDisplayList=lambda max_displays, ids, count: (
            0,
            list(BOUNDS),
            len(BOUNDS),
        ),
        CGDisplayBounds=bounds,
    )


def window(
    bounds: tuple[float, float, float, float],
    window_id: int | None = 42,
) -> WindowInfo:
    return WindowInfo(
        app="Mail",
        bundle_id="com.apple.mail",
        pid=501,
        title="Re: Budget",
        window_id=window_id,
        bounds=bounds,
        layer=0,
        sharing=1,
        on_screen=True,
    )


async def test_window_scope_captures_the_window():
    runner = FakeRunner()
    await ScreenShot(runner, quartz()).take(window((100, 100, 800, 600)), "window")
    command = runner.calls[0]
    assert command[:5] == ("screencapture", "-x", "-o", "-l", "42")
    assert command[5:7] == ("-t", "png")
    assert command[7].endswith("screen.png")


async def test_screen_scope_captures_the_display_holding_the_window():
    runner = FakeRunner()
    await ScreenShot(runner, quartz()).take(window((1900, 100, 200, 200)), "screen")
    assert runner.calls[0][2:4] == ("-R", "1440,0,1920,1080")


async def test_a_large_capture_is_scaled_to_the_model_size():
    runner = FakeRunner((1000, 2000))
    _, width, height = await ScreenShot(runner, quartz()).take(None, "screen")
    assert width <= 1568
    assert width / height == pytest.approx(2.0, abs=0.01)
    assert width * height <= 1_150_000


async def test_the_jpeg_decodes_from_base64():
    runner = FakeRunner()
    jpeg, _, _ = await ScreenShot(runner, quartz()).take(None, "screen")
    assert base64.b64decode(jpeg).startswith(b"\xff\xd8")


async def test_a_missing_screen_recording_grant_raises_access_error():
    runner = FakeRunner()
    with pytest.raises(AccessError) as caught:
        await ScreenShot(runner, quartz(preflight=False)).take(None, "screen")
    assert "Screen & System Audio Recording" in str(caught.value)
    assert runner.calls == []


async def test_a_capture_past_its_limit_raises_a_sentence():
    runner = FakeRunner(error=TimeoutError())
    with pytest.raises(RuntimeError, match="time limit") as caught:
        await ScreenShot(runner, quartz()).take(None, "screen")
    assert str(caught.value) == TIMED_OUT


async def test_a_refused_window_capture_logs_its_facts_and_asks_for_a_retry():
    runner = FakeRunner(window_error=OsaError("could not create image from window", returncode=1))
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="WARNING")
    try:
        with pytest.raises(RuntimeError, match="look_at_screen again to retry"):
            await ScreenShot(runner, quartz()).take(window((100, 100, 800, 600)), "window")
    finally:
        logger.remove(sink)
    assert [call[2] for call in runner.calls] == ["-o"]
    [line] = lines
    for fact in (
        "window 42",
        "Mail (pid 501)",
        "«Re: Budget»",
        "layer 0",
        "sharing 1",
        "on screen True",
        "bounds (100.0, 100.0, 800.0, 600.0)",
        "display 1",
        "exit 1",
        "could not create image from window",
    ):
        assert fact in line
