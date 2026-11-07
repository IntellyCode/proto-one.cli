from typing import Literal

from pydantic import BaseModel

from jarvis.contracts import AppraisalDraft


class DuelBatch(BaseModel):
    """The reply of one taste duel query.

    `choices` maps each comparison id to the item preferred, `A` or `B`. `tags` maps each item id
    to short feature tags of that item. Each appraisal's `source_ref` is the comparison id it
    appraises.
    """

    choices: dict[str, Literal["A", "B"]]
    tags: dict[str, list[str]] = {}
    appraisals: list[AppraisalDraft] = []
