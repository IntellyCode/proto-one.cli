from pydantic import BaseModel


class Retraction(BaseModel):
    """The owner withdrawing the rule `rule_id` in turn `turn_id`, in their words `quote`."""

    rule_id: str
    turn_id: str
    quote: str
