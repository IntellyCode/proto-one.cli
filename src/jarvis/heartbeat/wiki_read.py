from pydantic import BaseModel

from jarvis.contracts import PredictionDraft, WikiPage
from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome


class WikiRead(BaseModel):
    """A completed wiki read tick: the page as read, the prediction made first, and the outcome."""

    page: WikiPage
    prediction: PredictionDraft
    outcome: HeartbeatOutcome
