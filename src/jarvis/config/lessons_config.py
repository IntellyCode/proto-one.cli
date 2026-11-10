from pydantic import BaseModel, PositiveFloat


class LessonsConfig(BaseModel):
    """Lesson promotion window and the capture session cap in USD."""

    explicit_promote_days: int
    capture_budget_usd: PositiveFloat
