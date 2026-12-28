from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import InjectionKind


class Notice(Event):
    """News for System 1: the finished line `text` it reads, worded by its producer.

    `key` names the news: a waiting key takes the new text and a told key is ignored. The news
    lapses at `expires_ts`, and waits until told when it is None.
    """

    key: str
    kind: InjectionKind
    text: str
    expires_ts: float | None = None
