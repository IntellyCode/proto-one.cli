from pydantic import BaseModel

from jarvis.contracts import TurnState
from jarvis.turns.face_summary import FaceSummary


class FusionInputs(BaseModel):
    """The inputs of one fusion tick.

    `silence_ms` runs from the later of the last word end and the VAD stop; `p_audio` is the
    latest Smart Turn probability; `n_words` counts the words of the current utterance.
    """

    silence_ms: float
    p_audio: float | None
    face: FaceSummary
    state: TurnState
    n_words: int
