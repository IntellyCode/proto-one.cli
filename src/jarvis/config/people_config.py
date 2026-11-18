from pydantic import BaseModel, PositiveFloat, PositiveInt


class PeopleConfig(BaseModel):
    """Speaker identity bands, owner enrolment and segment splitting.

    A segment scores `known` at a cosine to a profile above `t_hi`, `tentative` between `t_lo`
    and `t_hi` when the runner-up trails by at least `tie_margin`, and `unknown` below `t_lo`.
    While the owner has no voice profile, the first unassigned voice track of a conversation
    that holds `owner_enrol_s` seconds of speech enrols as the owner.

    The starting bands sit inside the measured scores of CAM++ on this machine: segments of the
    same voice pool at a 5th percentile of 0.46 to 0.72 against the profile, segments of
    different voices reach at most 0.15, and the tie margin sits below the 5th percentile of the
    lead of the own voice over the other (0.12 to 0.62). The nightly `IdentityPass` refits the
    three values from corrections.

    A segment of `split_min_s` seconds or more is cut into runs of one voice: windows of
    `split_window_s` seconds every `split_hop_s` seconds join one group at a cosine of
    `split_similarity` or more, and the group labels are smoothed with a mode filter over
    `split_smooth_windows` windows. A window is voiced when `split_voiced_share` of its frames
    exceed `split_voiced_level` times the segment's 95th-percentile frame RMS, and a run under
    `split_min_run_s` seconds joins its neighbour.

    A run under `short_run_s` seconds that starts more than `stale_track_s` seconds after the
    latest labelled run takes the gallery's best match at that person's assignment threshold.
    """

    t_hi: float
    t_lo: float
    tie_margin: float
    owner_enrol_s: PositiveFloat
    split_min_s: PositiveFloat
    split_window_s: PositiveFloat
    split_hop_s: PositiveFloat
    split_similarity: float
    split_smooth_windows: PositiveInt
    split_voiced_level: PositiveFloat
    split_voiced_share: PositiveFloat
    split_min_run_s: PositiveFloat
    short_run_s: PositiveFloat
    stale_track_s: PositiveFloat
