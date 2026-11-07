from typing import Literal, Self

from pydantic import BaseModel

from jarvis.contracts import PauseRecord, Token
from jarvis.turns.face_summary import FaceSummary
from jarvis.turns.token_classifier import TokenClassifier
from jarvis.turns.turn_features import TurnFeatures

NO_FACE = FaceSummary(
    face_present=False,
    gaze=None,
    gaze_returned_to_agent=False,
    jaw_open=None,
    brow_lowerer_slope=None,
)
LABELS = {"committed": "end", "user_resumed": "hold", "committed_then_resumed": "false_commit"}


class PauseSample(BaseModel):
    """One logged pause as a calibration and replay sample.

    The features, `p_audio`, the last word and the face summary come from the pause's first
    tick. `label` is `end` for a commit, `hold` for a resume before any commit and
    `false_commit` for a resume within the window after a commit; `resume_ms` is the silence at
    which speech resumed, the pause's end. `face` feeds the fusion-rule baseline and reads as no
    face when the tick has none.
    """

    pause_id: str
    session: str
    features: TurnFeatures
    p_audio: float
    label: Literal["end", "hold", "false_commit"]
    resume_ms: float | None
    last_word: str | None
    face: FaceSummary

    @classmethod
    def from_record(cls, record: PauseRecord) -> Self | None:
        """Returns the sample of `record`.

        A censored record, or one whose first tick lacks features or a Smart Turn score, gives
        None.
        """
        tick = record.ticks[0]
        if record.censored or "features" not in tick or tick["p_audio"] is None:
            return None
        label = LABELS[record.outcome]
        tokens = [Token.model_validate(token) for token in tick["tokens"]]
        return cls(
            pause_id=record.pause_id,
            session=record.conversation_id,
            features=TurnFeatures.model_validate(tick["features"]),
            p_audio=tick["p_audio"],
            label=label,
            resume_ms=None if label == "end" else (record.ended_ts - record.started_ts) * 1000,
            last_word=TokenClassifier.last_word(tokens),
            face=FaceSummary.model_validate(tick["face"]) if "face" in tick else NO_FACE,
        )
