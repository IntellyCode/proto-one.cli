from jarvis.contracts.events.event import Event


class SessionFinished(Event):
    """One of the owner's Claude Code sessions ended a turn; `report` holds its final text."""

    session_id: str
    name: str
    cwd: str
    report: str
