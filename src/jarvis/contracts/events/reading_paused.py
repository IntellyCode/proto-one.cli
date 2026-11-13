from jarvis.contracts.events.event import Event


class ReadingPaused(Event):
    """An edge of the heartbeat's own reading; `paused` is true while it rests."""

    paused: bool
