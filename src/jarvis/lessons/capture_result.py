from pydantic import BaseModel

from jarvis.lessons.observation_draft import ObservationDraft
from jarvis.lessons.retraction import Retraction
from jarvis.lessons.rule_label import RuleLabel
from jarvis.lessons.thought_label import ThoughtLabel


class CaptureResult(BaseModel):
    """The reply of a capture pass: observations, rule labels, retractions and thought labels."""

    observations: list[ObservationDraft]
    labels: list[RuleLabel]
    retractions: list[Retraction]
    thought_labels: list[ThoughtLabel] = []
