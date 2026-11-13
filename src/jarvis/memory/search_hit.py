from typing import NamedTuple

from jarvis.contracts import Memory, RecalledItem


class SearchHit(NamedTuple):
    """One candidate of `Retriever.search`: its recalled item and its stored row.

    A turn hit carries the person who spoke it in `person_id`.
    """

    item: RecalledItem
    memory: Memory | None
    person_id: str | None = None
