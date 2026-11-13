from typing import Any, Literal

from pydantic import BaseModel, field_validator

from jarvis.contracts.literals import Feeling, HumourType


class AppraisalDraft(BaseModel):
    """The Claude-written fields of one appraisal, before code adds its identity and weight.

    `salience` is 1..3 and `elegance` -2..2. Each `bearing` item is
    `{family, trait_id, direction, sign}`. `agency` reads `owner` from the reply and holds it as
    `denis`, the value the database stores.
    """

    source_ref: str
    episode: str
    quote: str | None
    novelty: Literal["expected", "new", "surprising"]
    prediction_id: str | None
    prediction_outcome: Literal["hit", "partial", "miss"] | None
    concern_ids: list[str]
    conduciveness: Literal["helps", "hinders", "mixed", "neutral"]
    agency: Literal["self", "denis", "author", "world"]
    coping: Literal["handled", "within_reach", "beyond_me"]
    norm_fit: Literal["fits", "strains"]
    norm_commit_id: str | None
    feeling: Feeling
    salience: int
    elegance: int | None
    elegance_reason: str | None
    humour_type: HumourType | None
    bearing: list[dict[str, Any]] = []
    reason: str

    @field_validator("agency", mode="before")
    @classmethod
    def _owner_agency(cls, value: Any) -> Any:
        return "denis" if value == "owner" else value
