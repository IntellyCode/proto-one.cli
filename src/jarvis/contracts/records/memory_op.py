from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import MemoryKind, Visibility


class MemoryOp(BaseModel):
    """One write operation on the memory store, addressed to a memory by `target_id`.

    `speaker_id`, `subject_id` and `visibility` are the person attributes of the memory an `add`
    or `update` writes.
    """

    op: Literal["add", "update", "archive", "touch", "annotate"]
    kind: MemoryKind
    target_id: str | None
    text: str | None
    attrs: dict[str, Any] = {}
    importance: float | None
    confidence: float | None
    source_turn_ids: list[str] = []
    scope: str | None
    speaker_id: str | None = None
    subject_id: str | None = None
    visibility: Visibility = "shared"
