from typing import Any

from textual.app import ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import Tabs
from textual.widgets._tabs import Underline

SNAP_S = 0.15


class SnapUnderline(Underline):
    """The tab underline; every animation of it lasts `SNAP_S`."""

    def animate(self, attribute: str, value: Any, **options: Any) -> None:
        """Animates `attribute` to `value` over `SNAP_S` seconds."""
        super().animate(attribute, value, **{**options, "duration": SNAP_S})


class SnapTabs(Tabs):
    """The `Tabs` widget whose underline moves to the active tab in `SNAP_S` seconds."""

    def compose(self) -> ComposeResult:
        """Yields the tab list and the `SnapUnderline`."""
        with Container(id="tabs-scroll"):
            with Vertical(id="tabs-list-bar"):
                with Horizontal(id="tabs-list"):
                    yield from self._tabs
                yield SnapUnderline()
