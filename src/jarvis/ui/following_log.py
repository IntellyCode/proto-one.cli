from collections.abc import Callable
from typing import Any

from rich.console import RenderableType
from textual.widgets import RichLog


class FollowingLog(RichLog):
    """A log that follows its tail while the owner is at the bottom and holds its place above.

    `following` is true from the start. Scrolling up releases it; reaching the bottom (within one
    line) sets it again; a scroll position that a shorter content or a taller pane clamps to the
    bottom keeps it. Every `write` and every change of the pane's size scrolls to the end while
    `following` is set, and `redraw` rebuilds the content with the same following state and,
    above the bottom, the same scroll position.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.following = True

    def watch_scroll_y(self, old_value: float, new_value: float) -> None:
        """Releases following on a scroll up and sets it on reaching the bottom."""
        super().watch_scroll_y(old_value, new_value)
        if new_value < old_value:
            self.following = new_value >= self.max_scroll_y
        elif self.max_scroll_y - new_value <= 1:
            self.following = True

    def on_resize(self) -> None:
        """Scrolls to the end after a change of the pane's size while `following` is set."""
        if self.following:
            self.call_after_refresh(self.scroll_end, animate=False)

    def write(
        self,
        content: RenderableType | object,
        width: int | None = None,
        expand: bool = False,
        shrink: bool = True,
        scroll_end: bool | None = None,
        animate: bool = False,
    ) -> "FollowingLog":
        """Writes `content` and scrolls to the end when `following` is set."""
        super().write(
            content,
            width,
            expand,
            shrink,
            self.following if scroll_end is None else scroll_end,
            animate,
        )
        return self

    def redraw(self, draw: Callable[[], None]) -> None:
        """Clears the log and calls `draw` to write the content again."""
        following, y = self.following, self.scroll_y
        self.clear()
        self.following = following
        draw()
        if not following:
            self.call_after_refresh(self.scroll_to, y=y, animate=False)
