from jarvis.contracts.events.event import Event


class SpeechAbandoned(Event):
    """The speech input dropped its open utterance: the voice activity it tracked is over."""
