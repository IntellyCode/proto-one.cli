from typing import Any

from rich.text import Text
from textual.widgets import Static

from jarvis.ui.palette import BG, BRASS
from jarvis.ui.transcript_view import LABEL_WIDTH

ROWS = 3


class LiveText(Static):
    """The words being said right now, under the transcript: at most `ROWS` rows.

    The speaker label stands in the transcript's label column on the first row, the words sit
    beside it in italics and each correction draws in bold brass. `show` takes the wrapped rows,
    newest last, and the left offset of the transcript's column, and returns whether the number
    of rows changed. The widget has no height while
    it shows no words.
    """

    DEFAULT_CSS = f"""
    LiveText {{ height: auto; margin-top: 1; background: {BG}; display: none; }}
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__("", **kwargs)
        self._rows = 0

    def show(
        self, label: str, color: str, ink: str, rows: list[list[tuple[str, str]]], left: int = 0
    ) -> bool:
        """Shows `rows` of styled fragments under `label`, `left` cells in; no rows hides it."""
        self.styles.padding = (0, 0, 0, left)
        changed = len(rows) != self._rows
        self._rows = len(rows)
        self.display = bool(rows)
        text = Text(style=f"italic {ink}")
        for k, row in enumerate(rows):
            if k:
                text.append("\n")
            text.append((label if k == 0 else "").ljust(LABEL_WIDTH + 2), style=f"bold {color}")
            for style, piece in row:
                text.append(piece, style=f"bold {BRASS}" if style else None)
        self.update(text)
        return changed
