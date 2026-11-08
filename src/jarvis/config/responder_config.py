from typing import Self

from pydantic import BaseModel, PositiveFloat, model_validator

from jarvis.contracts.literals import Effort


class ResponderConfig(BaseModel):
    """Responder effort, thinking mode, turn cap, prompt budgets and the rolling context window.

    `handover_at`, `force_at` and `carry_verbatim` count tokens. A session whose reported context
    reaches `handover_at` hands over in the background to a new session seeded with a summary and
    the most recent `carry_verbatim` tokens of the conversation; at `force_at` the handover runs
    without a fresh summary. `context_window` is the context window of the responder's model.
    The four satisfy `carry_verbatim < handover_at < force_at < context_window`.
    `summary_budget_usd` caps one handover summary session in USD. `warm_at_start` sends one
    minimal query when the first session opens, so the system prompt is cached before the first
    turn.
    """

    effort: Effort
    thinking: str
    warm_at_start: bool
    max_turns: int
    context_budget_tokens: int
    carry_verbatim: int
    handover_at: int
    force_at: int
    context_window: int
    summary_budget_usd: PositiveFloat

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.carry_verbatim < self.handover_at < self.force_at < self.context_window:
            raise ValueError(
                "responder needs carry_verbatim < handover_at < force_at < context_window, got "
                f"{self.carry_verbatim}, {self.handover_at}, {self.force_at}, "
                f"{self.context_window}"
            )
        return self
