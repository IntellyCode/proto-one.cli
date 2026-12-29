from textual.screen import Screen

from jarvis.contracts.ports.clipboard_port import ClipboardPort
from jarvis.ui.transcript_view import TranscriptView


class SelectionCopier:
    """Copies the text the owner selected with the mouse to the clipboard.

    A selection that starts in a `TranscriptView` (the transcript and the agent view) copies the
    logical text of the rows it spans (`TranscriptView.copy_text`); a selection elsewhere copies
    what Textual extracts from the selected widgets. `copy` returns the copied text, or None when
    nothing is selected.
    """

    def __init__(self, clipboard: ClipboardPort) -> None:
        self._clipboard = clipboard

    def copy(self, screen: Screen) -> str | None:
        """Puts the selection of `screen` on the clipboard and returns it."""
        text = self._selected(screen)
        if not text:
            return None
        self._clipboard.put(text)
        return text

    def rows(self, screen: Screen) -> tuple[TranscriptView, int, int] | None:
        """Returns the view and the first and last row of the mouse selection that starts in one."""
        state = screen._select_state
        if state is None or state.end is None:
            return None
        start = state.start
        view = start.container
        if not isinstance(view, TranscriptView):
            return None
        begin = start.container_pointer_delta.y + start.container_initial_scroll_offset.y
        end = state.screen_offset.y - view.region.y + view.scroll_offset.y
        return view, max(min(begin, end), 0), max(begin, end)

    def shade(self, screen: Screen) -> None:
        """Shades the selected rows of the view the selection starts in and clears the others."""
        selected = self.rows(screen)
        for view in screen.query(TranscriptView):
            view.shade_rows(None if selected is None or selected[0] is not view else selected[1:])

    def _selected(self, screen: Screen) -> str | None:
        selected = self.rows(screen)
        if selected is None:
            return screen.get_selected_text()
        view, first, last = selected
        return view.copy_text(first, last)
