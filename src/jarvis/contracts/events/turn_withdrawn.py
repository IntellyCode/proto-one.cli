from jarvis.contracts.events.event import Event


class TurnWithdrawn(Event):
    """The reply started on the utterance `utterance_id` is withdrawn.

    `dropped` is set when the utterance closed unanswered, and its provisional words then leave
    the screen; unset, the speaker goes on and they stay.
    """

    utterance_id: str
    dropped: bool = False
