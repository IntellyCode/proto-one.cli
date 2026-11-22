from jarvis.contracts.events.event import Event


class TurnProvisional(Event):
    """The words of the owner's utterance at the moment System 1 starts its reply on them.

    `utterance_id` names the utterance, `text` is its lexicon-corrected transcript and `end_ts`
    is the wall-clock end of its last word.
    """

    utterance_id: str
    text: str
    end_ts: float
