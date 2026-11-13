from jarvis.contracts.events.event import Event


class OffRecordChanged(Event):
    """An edge of the conversation's record state; `on` is true while turns stay off the record."""

    on: bool
