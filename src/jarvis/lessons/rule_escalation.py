from pydantic import BaseModel


class RuleEscalation(BaseModel):
    """One group or rule a lessons pass hands to Opus for deep reasoning.

    `item` names the group (`G-<n>`) or the rule id, `question` is the question the stronger model
    answers, and `reason` says why the pass leaves the item to that model.
    """

    item: str
    question: str
    reason: str
