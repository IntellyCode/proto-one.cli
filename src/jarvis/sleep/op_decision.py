from typing import Literal

from pydantic import BaseModel


class OpDecision(BaseModel):
    """The decision on one candidate memory against its stored neighbours.

    `add` stores the candidate as a new memory, `update` replaces the neighbour `target_id` with
    `text`, `archive` retires the neighbour `target_id`, and `none` keeps memory as it is.
    """

    candidate_index: int
    op: Literal["add", "update", "archive", "none"]
    target_id: str | None = None
    text: str | None = None
