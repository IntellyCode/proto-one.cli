from jarvis.contracts.events.event import Event


class TurnReceived(Event):
    """System 1 has received the words of the utterance `utterance_id`.

    The provisional turn of the utterance draws in full colour from this event until a newer
    `TurnProvisional` of the same utterance draws it dim again.
    """

    utterance_id: str
