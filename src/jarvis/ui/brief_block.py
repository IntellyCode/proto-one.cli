from textual.events import Click
from textual.message import Message
from textual.widgets import Static


class BriefBlock(Static):
    """The Brief block of the agent view; a click posts `Clicked`."""

    class Clicked(Message):
        """The owner clicked the Brief block."""

    def on_click(self, event: Click) -> None:
        """Posts `Clicked`."""
        event.stop()
        self.post_message(self.Clicked())
