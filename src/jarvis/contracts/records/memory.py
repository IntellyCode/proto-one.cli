from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import MemoryKind


class Memory(BaseModel):
    """One long-term memory item, as stored in the `memories` table."""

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
