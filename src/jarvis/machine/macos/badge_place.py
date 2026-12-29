import json
from pathlib import Path

from loguru import logger

MARGIN = 24.0

Frame = tuple[float, float, float, float]
"""A screen rectangle as x, y, width and height in points, origin at the bottom left."""


class BadgePlace:
    """Where the badge sits: a remembered origin kept inside a screen's visible frame.

    The visible frame leaves out the menu bar and the Dock. `origin(frames)` returns the origin
    saved in `path` when one of `frames` holds it, moved inside that frame, else the bottom-right
    corner of the first frame, `MARGIN` points in from both edges. `save(origin, frames)` keeps
    the origin, moved inside the frame nearest to it, and returns the kept origin.
    """

    def __init__(self, path: Path, size: tuple[float, float]):
        self._path = path
        self._width, self._height = size

    def origin(self, frames: list[Frame]) -> tuple[float, float]:
        """Returns the badge's origin on `frames`, the first being the main screen."""
        saved = self._read()
        if saved is not None:
            for frame in frames:
                if _contains(frame, saved):
                    return self._inside(saved, frame)
        x, y, width, _ = frames[0]
        return (x + width - self._width - MARGIN, y + MARGIN)

    def save(self, origin: tuple[float, float], frames: list[Frame]) -> tuple[float, float]:
        """Keeps `origin` inside the nearest frame, writes it and returns it."""
        frame = min(frames, key=lambda f: _distance(f, origin))
        kept = self._inside(origin, frame)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"x": kept[0], "y": kept[1]}), encoding="utf-8")
        except OSError as error:
            logger.warning("Badge position not saved: {}", error)
        return kept

    def _inside(self, origin: tuple[float, float], frame: Frame) -> tuple[float, float]:
        x, y, width, height = frame
        return (
            min(max(origin[0], x), x + width - self._width),
            min(max(origin[1], y), y + height - self._height),
        )

    def _read(self) -> tuple[float, float] | None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return (float(data["x"]), float(data["y"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None


def _contains(frame: Frame, point: tuple[float, float]) -> bool:
    x, y, width, height = frame
    return x <= point[0] <= x + width and y <= point[1] <= y + height


def _distance(frame: Frame, point: tuple[float, float]) -> float:
    x, y, width, height = frame
    dx = max(x - point[0], 0.0, point[0] - (x + width))
    dy = max(y - point[1], 0.0, point[1] - (y + height))
    return dx * dx + dy * dy
