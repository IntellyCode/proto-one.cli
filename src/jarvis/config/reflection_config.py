from typing import Self

from pydantic import BaseModel, Field, PositiveInt, model_validator

from jarvis.contracts.literals import SelfEffort


class ReflectionConfig(BaseModel):
    """System 2's effort, rolling context window and calibration block size.

    The model runs under the Claude role `reflect`. `bar_window` is the number of recent thoughts
    the calibration bar line counts, `max_cases` the number of calibration cases in the session
    prompt, and `max_rules` is the number of System 2 rules its session prompt lists.
    `carry_verbatim`, `handover_at`, `force_at` and `context_window` follow the responder's
    rolling window and satisfy `carry_verbatim < handover_at < force_at < context_window`.
    With `cut_in`, a second thought that arrives while System 1's speech plays stops it at the
    next word, and System 1 carries on from there.
    """

    effort: SelfEffort
    bar_window: PositiveInt
    max_cases: int = Field(ge=0)
    max_rules: PositiveInt
    cut_in: bool
    carry_verbatim: int
    handover_at: int
    force_at: int
    context_window: int

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.carry_verbatim < self.handover_at < self.force_at < self.context_window:
            raise ValueError(
                "reflection needs carry_verbatim < handover_at < force_at < context_window, got "
                f"{self.carry_verbatim}, {self.handover_at}, {self.force_at}, "
                f"{self.context_window}"
            )
        return self
