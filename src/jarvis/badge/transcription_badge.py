import json
import math
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

LEVEL_INTERVAL_S = 0.05
FLOOR_DB = -55.0
SPAN_DB = 40.0
STATES = ("recording", "finishing", "pasted", "hidden")


class TranscriptionBadge:
    """The floating badge that shows a transcription recording, drawn by its own process.

    `start()` launches `python -m jarvis.badge.badge_helper <position_file>`, which stays hidden
    until a state arrives. Each call writes one JSON line to the helper's stdin: `state(name)`
    with one of `STATES`, and `level(rms)` with the block's level mapped from `FLOOR_DB` over
    `SPAN_DB` decibels onto 0 to 1, at most once every `LEVEL_INTERVAL_S` seconds. A helper that
    has gone logs one WARNING and the calls carry on silently. `close()` closes the pipe, which
    ends the helper, and waits two seconds before it kills it.
    """

    def __init__(
        self,
        position_file: Path,
        popen: Callable[..., Any] = subprocess.Popen,
        now: Callable[[], float] = time.monotonic,
    ):
        self._position_file = position_file
        self._popen = popen
        self._now = now
        self._process: Any = None
        self._last_level = -math.inf
        self._broken = False

    def start(self):
        """Launches the helper process."""
        self._process = self._popen(
            [sys.executable, "-m", "jarvis.badge.badge_helper", str(self._position_file)],
            stdin=subprocess.PIPE,
            text=True,
        )

    def state(self, name: str):
        """Shows the badge in state `name`, or hides it for `hidden`."""
        if name not in STATES:
            raise ValueError(f"unknown badge state {name!r}")
        self._send({"state": name})

    def level(self, rms: float):
        """Sends the level of one microphone block, rate-limited."""
        moment = self._now()
        if moment - self._last_level < LEVEL_INTERVAL_S:
            return
        self._last_level = moment
        db = 20 * math.log10(max(rms, 1e-6))
        self._send({"level": round(min(1.0, max(0.0, (db - FLOOR_DB) / SPAN_DB)), 3)})

    def close(self):
        """Ends the helper."""
        process, self._process = self._process, None
        if process is None:
            return
        try:
            process.stdin.close()
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()

    def _send(self, message: dict[str, Any]):
        if self._process is None or self._broken:
            return
        try:
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as error:
            self._broken = True
            logger.warning("Transcription badge stopped: {}", error)
