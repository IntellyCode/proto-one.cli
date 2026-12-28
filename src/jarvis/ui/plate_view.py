from datetime import datetime

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text
from textual.widgets import Static

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BG, INK, INK_DIM, WARM


class PlateView(Static, can_focus=True):
    """A read-only page of the brain view, redrawn from `BrainState` by `show`.

    Subclasses implement `draw`. `heading`, `table` and `clock` are the shared building blocks
    of every page.
    """

    DEFAULT_CSS = f"""
    PlateView {{ padding: 0 4; background: {BG}; color: {INK}; height: 1fr; overflow-y: auto; }}
    """

    def show(self, state: BrainState) -> None:
        """Redraws the page from `state`."""
        self.update(self.draw(state))

    def draw(self, state: BrainState) -> RenderableType:
        """Returns the page drawn from `state`."""
        raise NotImplementedError

    @staticmethod
    def heading(title: str, note: str = "") -> Text:
        """Returns a page or section heading with a dim note after it."""
        text = Text(title, style=f"bold {WARM}")
        if note:
            text.append("   " + note, style=INK_DIM)
        return text

    @staticmethod
    def table(
        columns: list[str],
        rows: list[tuple[str, ...]],
        accent: int | None = None,
        color: str = WARM,
    ) -> Table:
        """Returns a borderless table of `rows`; column `accent` draws in `color`.

        A cell wider than its column wraps onto further lines.
        """
        table = Table(
            box=None,
            pad_edge=False,
            show_edge=False,
            expand=True,
            header_style=f"bold {INK_DIM}",
            style=f"{INK} on {BG}",
        )
        for column in columns:
            table.add_column(column, overflow="fold")
        for row in rows:
            table.add_row(
                *[Text(cell, style=color if k == accent else INK) for k, cell in enumerate(row)]
            )
        return table

    @staticmethod
    def clock(ts: float) -> str:
        """Returns the local `HH:MM` of `ts`."""
        return datetime.fromtimestamp(ts).strftime("%H:%M")
