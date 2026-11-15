from pydantic import BaseModel

from jarvis.worker_types.rule_citation import RuleCitation


class NewType(BaseModel):
    """A new worker type the skill pass drafts.

    `name` and `when` are the type's front matter, `skill` its text, `tasks` the tasks it rests on
    and `reason` why the pass proposes it, and `citations` the evidence of each line of `skill`.
    """

    name: str
    when: str
    skill: str
    tasks: list[str]
    reason: str = ""
    citations: list[RuleCitation] = []
