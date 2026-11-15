from pydantic import BaseModel

from jarvis.worker_types.rule_citation import RuleCitation


class TypeRevision(BaseModel):
    """A revision the skill pass drafts for one type.

    `type` is the type's slug, `when` its new line with None keeping the current one, `skill` the
    whole new text, `tasks` the tasks the change rests on and `reason` why the pass proposes it,
    and `citations` the evidence of each line of `skill`.
    """

    type: str
    when: str | None = None
    skill: str
    tasks: list[str]
    reason: str = ""
    citations: list[RuleCitation] = []
