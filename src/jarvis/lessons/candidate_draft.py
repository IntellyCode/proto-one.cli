from pydantic import BaseModel


class CandidateDraft(BaseModel):
    """One group's answer from the nightly pass: whether it is one rule, and that rule's wording.

    `group` names the group as `G-<n>`, `same_rule` says whether its observations express one
    standing wish or one recurring mistake, `text` and `rule_reason` hold the rule and the clause
    that makes it generalise when they do, and `reason` says in one sentence what the observations
    share or where they part.
    """

    group: str
    same_rule: bool
    text: str | None
    rule_reason: str | None
    reason: str
