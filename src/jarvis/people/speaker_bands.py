from pydantic import BaseModel


class SpeakerBands(BaseModel):
    """The identity bands of a cosine score to a voice profile.

    A score is `known` at `t_hi` or above, `tentative` from `t_lo` up to `t_hi` and `unknown`
    below `t_lo`. A `known` score adds its segment to the profile when it leads the runner-up by
    `tie_margin` or more.

    `per_person` holds each person's equal-error threshold between their own gallery and every
    other gallery embedding; a person's known floor is the larger of `t_hi` and theirs, and their
    assignment threshold the midpoint of `t_lo` and that floor.
    """

    t_hi: float
    t_lo: float
    tie_margin: float
    per_person: dict[str, float] = {}
