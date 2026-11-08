from jarvis.contracts.events.event import Event
from jarvis.contracts.records.name_hit import NameHit


class NameHeard(Event):
    """A name hit while the gate is closed; its sentence opens the next user utterance."""

    utterance_id: str
    hit: NameHit
