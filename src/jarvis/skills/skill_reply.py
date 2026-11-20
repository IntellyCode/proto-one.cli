from pydantic import BaseModel

from jarvis.skills.new_type import NewType
from jarvis.skills.skill_escalation import SkillEscalation
from jarvis.skills.type_revision import TypeRevision


class SkillReply(BaseModel):
    """The skill pass's reply: new types, revisions and escalated items."""

    new: list[NewType] = []
    revise: list[TypeRevision] = []
    escalate: list[SkillEscalation] = []
