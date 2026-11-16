from typing import Self

from pydantic import BaseModel, PositiveFloat, model_validator

from jarvis.contracts.literals import SelfEffort


class ResponderConfig(BaseModel):
    """Responder effort, thinking mode, prompt budgets and the rolling context window.

    `handover_at`, `force_at` and `carry_verbatim` count tokens. A session whose reported context
    reaches `handover_at` hands over in the background to a new session seeded with a summary and
    the most recent `carry_verbatim` tokens of the conversation; at `force_at` the handover runs
    without a fresh summary. `context_window` is the context window of the responder's model.
    The four satisfy `carry_verbatim < handover_at < force_at < context_window`.
    `summary_budget_usd` caps one handover summary session in USD. `warm_at_start` sends one
    minimal query when the first session opens, so the system prompt is cached before the first
    turn. `read_files` gives System 1 the `Read`, `Glob` and `Grep` tools over its folder.
    `effort` is `medium` or `high`. `connection_line` lists the lines spoken when the
    connection to Claude drops; `{owner}` stands for the owner's name. `early_tolerance_ms` is
    the margin within which an early reply's transcript reaches the end of the speech and is kept.
    `early_reply` switches the early reply on: System 1 starts a reply at each pause from the
    words heard so far; off, every turn is answered from the final transcript at the end of turn.
    """

    effort: SelfEffort
    connection_line: list[str]
    thinking: str
    warm_at_start: bool
    read_files: bool = True
    early_reply: bool = False
    early_tolerance_ms: int = 120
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
