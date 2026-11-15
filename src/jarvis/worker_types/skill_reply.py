from pydantic import BaseModel

from jarvis.worker_types.new_type import NewType
from jarvis.worker_types.skill_escalation import SkillEscalation
from jarvis.worker_types.type_revision import TypeRevision


class SkillReply(BaseModel):
    """The skill pass's reply: new types, revisions and escalated items."""

    new: list[NewType] = []
    revise: list[TypeRevision] = []
    escalate: list[SkillEscalation] = []
