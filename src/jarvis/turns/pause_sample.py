from typing import Any, Literal, Self

from pydantic import BaseModel

from jarvis.contracts import PauseRecord, Token
from jarvis.turns.feature_extractor import closing_mark
from jarvis.turns.turn_features import TurnFeatures

LABELS = {"committed": "end", "user_resumed": "hold", "committed_then_resumed": "false_commit"}


class PauseSample(BaseModel):
    """One logged pause as a calibration and replay sample.

    The features and `p_audio` come from the pause's first tick; the closing mark is read from
    the record's token copy, which sits in the first tick for both stored shapes, cut to the first
    tick's `token_count` when the tick holds one, and feature names the current `TurnFeatures`
    lacks are dropped, so every stored rule version reads the same way.
    `label` is `end` for a commit, `hold` for a resume before any commit and `false_commit` for a
    resume within the window after a commit; `resume_ms` is the silence at which speech resumed,
    the pause's end. `person_id` is the speaker of the pause, set by `PauseLabeller`, and None
    from `from_record`.
    """

    pause_id: str
    session: str
    features: TurnFeatures
    p_audio: float
    label: Literal["end", "hold", "false_commit"]
    resume_ms: float | None
    person_id: str | None

    @classmethod
    def from_record(cls, record: PauseRecord) -> Self | None:
        """Returns the sample of `record`.

        A censored commit is an end sample: playback began inside its resume window and the owner
        did not take the turn back, so the commit stands as an end. A censored resume gives None,
        as does a record whose first tick lacks features or a Smart Turn score.
        """
        tick = record.ticks[0]
        if (
            (record.censored and record.outcome != "committed")
            or "features" not in tick
            or tick["p_audio"] is None
        ):
            return None
        label = LABELS[record.outcome]
        dicts = _token_dicts(record.ticks)
        if "token_count" in tick:
            dicts = dicts[: tick["token_count"]]
        tokens = [Token.model_validate(token) for token in dicts]
        stored = tick["features"] | {"closing_mark": closing_mark(tokens)}
        return cls(
            pause_id=record.pause_id,
            session=record.conversation_id,
            features=TurnFeatures.model_validate(stored),
            p_audio=tick["p_audio"],
            label=label,
            resume_ms=None if label == "end" else (record.ended_ts - record.started_ts) * 1000,
            person_id=None,
        )


def _token_dicts(ticks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns the record's token copy, read from the first tick that holds one."""
    return next((tick["tokens"] for tick in ticks if "tokens" in tick), [])
