from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import InjectionKind


class NoticeTold(Event):
    """System 1 has the notice `key` for good."""

    key: str
    kind: InjectionKind
