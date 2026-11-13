from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import MemoryKind, Visibility


class Memory(BaseModel):
    """One long-term memory item, as stored in the `memories` table.

    `speaker_id` is the person who said what the memory holds and `subject_id` the person it is
    about. A `private` memory belongs to its subject; a `shared` memory belongs to everyone
    present. `core_rank` is the memory's place in the core set, 1 first, or None outside it.
    `strength` is the memory's stability in days, the time over which its retrievability falls
    to 0.9, and `last_accessed_ts` the time of its last use.
    """

    id: str
    kind: MemoryKind
    text: str
    attrs: dict[str, Any]
    importance: float
    strength: float = 1.0
    access_count: int = 0
    last_accessed_ts: float
    created_ts: float
    valid_from: float | None
    valid_to: float | None
    supersedes_id: str | None
    confidence: float = 0.7
    status: Literal["active", "archived"]
    source_turn_ids: list[str]
    scope: str | None
    speaker_id: str | None = None
    subject_id: str | None = None
    visibility: Visibility = "shared"
    core_rank: int | None = None
