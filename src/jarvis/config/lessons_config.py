from pydantic import BaseModel, PositiveFloat


class LessonsConfig(BaseModel):
    """Lesson promotion and injection limits and the capture session cap in USD."""

    explicit_promote_days: int
    max_injected: int
    max_injected_tokens: int
    capture_budget_usd: PositiveFloat
