from rich.text import Text
from textual.widgets import RichLog

from jarvis.ui.palette import BG, INK, INK_DIM, STEEL, WARM


class TranscriptView(RichLog):
    """The transcript pane: the lines the line UI prints, in order, kept for the whole session.

    Lines from Denis draw warm, lines from Jarvis steel, the rest dim. The pane follows the tail
    while scrolled to the bottom and holds its position while scrolled up.
    """

    DEFAULT_CSS = f"""
    TranscriptView {{ background: {BG}; color: {INK}; padding: 0 2; scrollbar-size: 1 1; }}
    """

    def __init__(self, **kwargs):
        super().__init__(wrap=True, markup=False, highlight=False, **kwargs)
        self.printed: list[str] = []

    def add(self, line: str | Text, dim: bool = False):
        """Appends `line`, which may span several terminal lines, to the pane and `printed`.

        A string draws in its speaker's colour, dim for a `dim` line; a `Text` keeps the styles
        it carries.
        """
        text = line if isinstance(line, Text) else Text(
            line, style=INK_DIM if dim else _style(line)
        )
        self.printed.append(text.plain)
        self.write(text, scroll_end=self.is_vertical_scroll_end)


def _style(line: str) -> str:
    if line.startswith(("You:", "> ")):
        return WARM
    if line.startswith("Jarvis:"):
        return STEEL
    return INK_DIM
