from typing import Literal

from pydantic import BaseModel


class RuleDecision(BaseModel):
    """One change the weekly review makes to the rule set.

    `op` names the change, `rule_ids` the rules it touches, `texts` the new rule texts in order,
    `examples` the contrastive examples, `retired_reason` the reason a rule is retired, and
    `observation_ids` the evidence that justifies the change; `reason` says what evidence led to
    it.
    """

    op: Literal["reword", "add_example", "merge", "split", "retire"]
    rule_ids: list[str]
    texts: list[str] = []
    examples: list[str] = []
    retired_reason: Literal["superseded", "harmful", "dormant"] | None = None
    observation_ids: list[str] = []
    reason: str
