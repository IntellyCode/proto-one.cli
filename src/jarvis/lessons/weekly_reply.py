from pydantic import BaseModel

from jarvis.lessons.rule_decision import RuleDecision
from jarvis.lessons.rule_escalation import RuleEscalation


class WeeklyReply(BaseModel):
    """The weekly review's reply.

    It holds one decision per rule set that changes and the rules it escalates to Opus.
    """

    decisions: list[RuleDecision]
    escalate: list[RuleEscalation] = []
