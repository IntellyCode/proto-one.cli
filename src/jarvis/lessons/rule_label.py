from typing import Literal

from pydantic import BaseModel


class RuleLabel(BaseModel):
    """Whether the assistant turn `turn_id` applied or violated the injected rule `rule_id`.

    `quote` holds the sentence of the turn that shows it.
    """

    turn_id: str
    rule_id: str
    label: Literal["applied", "violated", "n/a"]
    quote: str
