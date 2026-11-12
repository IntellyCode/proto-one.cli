from jarvis.contracts.events.event import Event


class ExchangeRecorded(Event):
    """The end of System 1's generation for a turn, with the exchange rendered as signal lines."""

    conversation_id: str
    turn_id: str
    lines: list[str]
