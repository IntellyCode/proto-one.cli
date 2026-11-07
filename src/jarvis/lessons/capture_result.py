from pydantic import BaseModel

from jarvis.lessons.observation_draft import ObservationDraft
from jarvis.lessons.retraction import Retraction
from jarvis.lessons.rule_label import RuleLabel


class CaptureResult(BaseModel):
    """The reply of a capture pass: observations, rule labels and retractions of a conversation."""

    observations: list[ObservationDraft]
    labels: list[RuleLabel]
    retractions: list[Retraction]
