from jarvis.contracts.events.event import Event
from jarvis.contracts.records.turn_record import TurnRecord


class TurnRecorded(Event):
    """A turn written to the conversation log.

    `utterance_open` is true for a voice user turn that leaves its utterance open: the owner
    goes on speaking after the words the turn holds.
    """

    record: TurnRecord
    utterance_open: bool = False
