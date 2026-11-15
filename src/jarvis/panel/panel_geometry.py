"""Pure placement math for a panel's frame and for the 3D camera."""

import math
from typing import Any

TITLE_BAR = 19
MIN_WIDTH = 200.0
MIN_HEIGHT = 120.0


def panel_frame(
    visible: tuple[float, float, float, float],
    width: float,
    height: float,
    index: int,
) -> tuple[float, float, float, float]:
    """Returns the frame a new panel takes inside a screen's visible frame.

    Args:
        visible: The visible frame as `(x, y, width, height)`, with AppKit's bottom-left origin.
        width: The preferred panel width.
        height: The preferred panel height.
        index: The panel's cascade slot, counted from the frame's top right.

    Returns:
        The frame `(x, y, width, height)` the panel takes.
    """
    vx, vy, vw, vh = visible
    w = min(width, 0.8 * vw)
    h = min(height, 0.8 * vh)
    offset = 28 * (index % 8)
    x = max(vx, vx + vw - w - 24 - offset)
    y = max(vy, vy + vh - h - 24 - offset)
    return (x, y, w, h)


def nearest_visible(
    cx: float,
    cy: float,
    visibles: list[tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    """Returns the visible frame nearest a point.

    Args:
        cx: The point's horizontal coordinate.
        cy: The point's vertical coordinate.
        visibles: The visible frame of every screen, each as `(x, y, width, height)`.

    Returns:
        The visible frame with the smallest distance from the point to its edge.
    """

    def gap(visible: tuple[float, float, float, float]) -> float:
        vx, vy, vw, vh = visible
        return math.hypot(max(vx - cx, 0.0, cx - (vx + vw)), max(vy - cy, 0.0, cy - (vy + vh)))

    return min(visibles, key=gap)


def clamp_frame(
    frame: tuple[float, float, float, float],
    visibles: list[tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    """Returns a stored content frame fitted onto the current screens.

    Args:
        frame: The content rectangle `(x, y, width, height)` with AppKit's bottom-left origin.
        visibles: The visible frame of every screen, each as `(x, y, width, height)`.

    Returns:
        `frame` moved fully onto the visible frame nearest to its center, with room for the title
        bar above it, and shrunk to that visible frame when larger, with a width and height of at
        least `MIN_WIDTH` and `MIN_HEIGHT`. A frame whose content and title bar sit inside a
        visible frame comes back unchanged.
    """
    x, y, w, h = frame
    vx, vy, vw, vh = nearest_visible(x + w / 2, y + h / 2, visibles)
    w = min(max(w, MIN_WIDTH), vw)
    h = min(max(h, MIN_HEIGHT), vh - TITLE_BAR)
    x = min(max(x, vx), vx + vw - w)
    y = min(max(y, vy), vy + vh - TITLE_BAR - h)
    return (x, y, w, h)


def fit_frame(
    content: tuple[float, float, float, float],
    size: tuple[float, float],
    visibles: list[tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    """Returns a content rectangle resized to a page's own size.

    Args:
        content: The panel's content rectangle `(x, y, width, height)`.
        size: The content's width and height.
        visibles: The visible frame of every screen, each as `(x, y, width, height)`.

    Returns:
        The content rectangle at `size`, capped at 0.8 of the width and height of the visible
        frame nearest its center, with a width and height of at least `MIN_WIDTH` and
        `MIN_HEIGHT`, its top-right corner kept, and fitted onto the visible frames with
        `clamp_frame`.
    """
    x, y, w, h = content
    _, _, vw, vh = nearest_visible(x + w / 2, y + h / 2, visibles)
    width = max(min(size[0], 0.8 * vw), MIN_WIDTH)
    height = max(min(size[1], 0.8 * vh), MIN_HEIGHT)
    return clamp_frame((x + w - width, y + h - height, width, height), visibles)


def free_slot(used: set[int]) -> int:
    """Returns the lowest cascade slot outside `used`.

    Args:
        used: The slots the open panels hold.

    Returns:
        The first of 0, 1, 2, ... outside `used`.
    """
    slot = 0
    while slot in used:
        slot += 1
    return slot


def rect_tuple(rect: Any) -> tuple[float, float, float, float]:
    """Returns an AppKit rectangle as `(x, y, width, height)`.

    Args:
        rect: An `NSRect`, whose `origin` holds `x` and `y` and whose `size` holds `width` and
            `height`.

    Returns:
        The rectangle's origin and size as four floats.
    """
    return (rect.origin.x, rect.origin.y, rect.size.width, rect.size.height)


def camera_place(
    low: tuple[float, float, float], high: tuple[float, float, float]
) -> tuple[tuple[float, float, float], float]:
    """Returns a box's center and the camera distance that frames it.

    Args:
        low: The box's corner with the lowest coordinates.
        high: The box's corner with the highest coordinates.

    Returns:
        The box's center and the distance from it to the camera.
    """
    center = ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2)
    radius = math.dist(low, high) / 2
    distance = max(radius, 1e-3) * 2.5
    return (center, distance)
