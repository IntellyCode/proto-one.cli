from jarvis.contracts.events.event import Event


class UserTextSubmitted(Event):
    """A line of text typed by the user in the terminal."""

    text: str
