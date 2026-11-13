from pydantic import BaseModel

from jarvis.lessons.candidate_draft import CandidateDraft
from jarvis.lessons.principle_text import PrincipleText
from jarvis.lessons.rule_escalation import RuleEscalation


class NightlyReply(BaseModel):
    """The nightly pass's reply.

    It holds one candidate per judged group, one wording per principle and the items it escalates
    to Opus.
    """

    candidates: list[CandidateDraft]
    principles: list[PrincipleText]
    escalate: list[RuleEscalation] = []
