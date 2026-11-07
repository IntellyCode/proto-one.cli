from pydantic import BaseModel


class Expression(BaseModel):
    """Facial affect estimate.

    Valence lies in -1..1, arousal and confidence in 0..1. Confidence is 0 when no face larger
    than 60 px is visible.
    """

    top_label: str | None
    valence: float | None
    arousal: float | None
    conf: float
