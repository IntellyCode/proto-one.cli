from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import ThoughtFate


class ThoughtResolved(Event):
    """The fate a passed thought reached.

    `turn_id` is the assistant turn that voiced it, set for `voiced`.
    """

    thought_id: str
    fate: ThoughtFate
    turn_id: str | None = None
