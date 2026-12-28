from jarvis.contracts.events.event import Event
from jarvis.contracts.records.turn_record import TurnRecord


class TurnRecorded(Event):
    """A turn written to the conversation log."""

    record: TurnRecord
