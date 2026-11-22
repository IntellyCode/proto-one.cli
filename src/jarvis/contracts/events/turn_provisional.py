from jarvis.contracts.events.event import Event


class TurnProvisional(Event):
    """The words of the owner's utterance at the moment System 1 starts its reply on them.

    `utterance_id` names the utterance and `text` is its lexicon-corrected transcript.
    """

    utterance_id: str
    text: str
