from typing import ClassVar, Literal

from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Activity, Gaze
from jarvis.contracts.records.expression import Expression


class HumanState(Event):
    """The aggregated picture of the person in front of the camera."""

    lossy: ClassVar[bool] = True

    present: bool
    n_people: int
    identity: Literal["owner", "unknown"] | None
    identity_conf: float
    attention: Gaze | None
    head_yaw_deg: float | None
    head_pitch_deg: float | None
    expression: Expression
    activity: Activity
    activity_conf: float
    description: str
    description_source: Literal["template"]
    description_age_s: float
