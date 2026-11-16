from jarvis.contracts.events.event import Event


class SpeakerCorrected(Event):
    """A correction of who spoke user turns: the turns now belong to `person_id`.

    `turn_ids` lists the corrected turns in conversation order, and `display` is the person's
    name or `Guest N`, the label their lines carry from now on.
    """

    turn_ids: list[str]
    person_id: str
    display: str
