from pydantic import BaseModel, PositiveFloat


class LessonsConfig(BaseModel):
    """Lesson promotion windows, the three pass budgets and the code's grouping thresholds.

    `explicit_promote_days` is the wait before an explicit candidate without a contradiction
    becomes a principle. `capture_budget_usd`, `nightly_budget_usd` and `weekly_budget_usd` cap
    the session cost of each pass. `inferred_window_days` is the evidence window of an inferred
    rule; a rule becomes a principle at `inferred_min_support` supporting observations from
    `inferred_min_sessions` sessions spanning `inferred_min_span_days`, and expires without
    support for `inferred_window_days`. `cluster_cosine` and `cluster_window_days` place two
    observations in one group when their vectors meet the cosine within the window, and
    `error_class_window_days` places two mistakes of one error class in one group.
    `merge_cosine` offers two rules to the weekly review as a merge. A rule is flagged
    `violated recently` once its violations within `violation_window_days`, plus the
    self-detected ones, reach `violation_weight`.
    """

    explicit_promote_days: int
    capture_budget_usd: PositiveFloat
    nightly_budget_usd: PositiveFloat
    weekly_budget_usd: PositiveFloat
    inferred_window_days: int
    inferred_min_support: int
    inferred_min_sessions: int
    inferred_min_span_days: int
    cluster_cosine: float
    cluster_window_days: int
    error_class_window_days: int
    merge_cosine: float
    violation_window_days: int
    violation_weight: float
