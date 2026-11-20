from jarvis.contracts.events.event import Event


class SessionBridgeFault(Event):
    """The session bridge met a file format it does not know; `reason` names file and field."""

    reason: str
