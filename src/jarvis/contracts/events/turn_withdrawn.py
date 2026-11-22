from jarvis.contracts.events.event import Event


class TurnWithdrawn(Event):
    """The reply started on the utterance `utterance_id` is withdrawn.

    The speaker went on or the utterance closed unanswered, and its provisional words leave the
    screen.
    """

    utterance_id: str
