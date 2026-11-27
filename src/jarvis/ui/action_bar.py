from typing import Any

from rich.text import Text
from textual.events import Click
from textual.message import Message
from textual.widget import Widget

from jarvis.ui.palette import BG, BRASS

OPERATIONS = ("open", "interrupt", "stop", "resume", "delete")
GAP = 2


class ActionBar(Widget):
    """A row of buttons, one per operation of `operations`, each drawn as its capitalised name.

    A click on a button posts `Pressed` with the operation.
    """

    DEFAULT_CSS = f"""
    ActionBar {{ height: 1; background: {BG}; }}
    """

    class Pressed(Message):
        """The owner pressed the button of `operation`."""

        def __init__(self, operation: str) -> None:
            super().__init__()
            self.operation = operation

    def __init__(self, operations: tuple[str, ...] = OPERATIONS, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.operations = operations
        self.styles.width = sum(len(o) + 2 for o in operations) + GAP * (len(operations) - 1)

    def render(self) -> Text:
        """Returns the buttons."""
        text = Text(no_wrap=True)
        for index, operation in enumerate(self.operations):
            text.append(" " * GAP * (index > 0))
            text.append(f" {operation.capitalize()} ", style=f"{BRASS} on #26231c")
        return text

    def operation_at(self, x: int) -> str | None:
        """Returns the operation of the button under column `x`."""
        start = 0
        for operation in self.operations:
            end = start + len(operation) + 2
            if start <= x < end:
                return operation
            start = end + GAP
        return None

    def on_click(self, event: Click) -> None:
        """Posts `Pressed` for the clicked button."""
        operation = self.operation_at(event.x)
        if operation is not None:
            self.post_message(self.Pressed(operation))
