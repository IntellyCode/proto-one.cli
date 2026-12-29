from jarvis.contracts.events.event import Event


class ClauseStarted(Event):
    """The first samples of a clause reach the device, or a written clause shows.

    `text` is the clause as spoken and `seconds` its audio length when the synthesis of the clause
    has finished by then, `None` while samples are still arriving and 0.0 for a written clause.
    """

    utterance_id: str
    clause_id: str
    text: str
    seconds: float | None
