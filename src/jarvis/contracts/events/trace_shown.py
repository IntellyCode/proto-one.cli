from jarvis.contracts.events.event import Event


class TraceShown(Event):
    """The last trace shown on the work page: the claim and its source lines."""

    claim: str
    lines: list[str]
