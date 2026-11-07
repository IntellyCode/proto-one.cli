from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import MemoryKind


class MemoryOp(BaseModel):
    """One write operation on the memory store, addressed to a memory by `target_id`."""

    op: Literal["add", "update", "archive", "touch", "annotate"]
    kind: MemoryKind
    target_id: str | None
    text: str | None
    attrs: dict[str, Any] = {}
    importance: float | None
    confidence: float | None
    source_turn_ids: list[str] = []
    scope: str | None
