"""The typing box: a TextArea that submits on Enter and breaks the line on Ctrl+J."""

from textual import events
from textual.message import Message
from textual.widgets import TextArea


class MessageBox(TextArea):
    """Multiline input that grows to three rows and scrolls beyond them.

    Enter posts `Submitted` with the whole text. Shift+Enter and Ctrl+J insert a newline, and a
    multi-line paste keeps its newlines. The up and down keys move the cursor while the box
    holds text.
    """

    class Submitted(Message):
        """Posted when Enter is pressed; `value` is the full text with its newlines."""

        def __init__(self, box: "MessageBox", value: str) -> None:
            super().__init__()
            self.box = box
            self.value = value

    def __init__(self, placeholder: str, disabled: bool, id: str) -> None:
        super().__init__(
            placeholder=placeholder,
            compact=True,
            show_line_numbers=False,
            disabled=disabled,
            id=id,
        )

    @property
    def value(self) -> str:
        """The current text."""
        return self.text

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Passes the up and down keys to the app while the box is empty."""
        if action in ("cursor_up", "cursor_down") and not self.text:
            return False
        return True

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "enter":
            event.stop()
            event.prevent_default()
            self.post_message(self.Submitted(self, self.text))
        elif event.key in ("shift+enter", "ctrl+j"):
            event.stop()
            event.prevent_default()
            self.insert("\n")
        else:
            await super()._on_key(event)
