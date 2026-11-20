from pydantic import BaseModel

from jarvis.skills.rule_citation import RuleCitation


class NewType(BaseModel):
    """A new learned skill the skill pass drafts.

    `name` and `when` are the skill's front matter, `skill` its text, `tasks` the tasks it rests on
    and `reason` why the pass proposes it, and `citations` the evidence of each line of `skill`.
    """

    name: str
    when: str
    skill: str
    tasks: list[str]
    reason: str = ""
    citations: list[RuleCitation] = []
