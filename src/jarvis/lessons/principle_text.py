from pydantic import BaseModel


class PrincipleText(BaseModel):
    """One principle's general wording from the nightly pass.

    `rule_id` names the principle, `text` its wording across every supporting observation, and
    `rule_reason` the clause that makes the wording generalise.
    """

    rule_id: str
    text: str
    rule_reason: str
