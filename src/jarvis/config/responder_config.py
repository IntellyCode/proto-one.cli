from typing import Any, Self

from pydantic import BaseModel, PositiveFloat, model_validator

from jarvis.contracts.literals import SelfEffort, Thinking


class ResponderConfig(BaseModel):
    """Responder effort, thinking mode, tools, write folders and the rolling context window.

    `handover_at`, `force_at` and `carry_verbatim` count tokens. A session whose reported context
    reaches `handover_at` hands over in the background to a new session seeded with a summary and
    the most recent `carry_verbatim` tokens of the conversation; at `force_at` the handover runs
    without a fresh summary. `context_window` is the context window of the responder's model.
    The four satisfy `carry_verbatim < handover_at < force_at < context_window`.
    `summary_budget_usd` caps one handover summary session in USD and `exchange_budget_usd` one
    exchange summary session. `warm_at_start` sends one
    minimal query when a fresh first session opens, so the system prompt is cached before the
    first turn; a resumed session is warm and receives none.
    `read_files` gives System 1 the `Read`, `Glob` and `Grep` tools over its folder.
    `tool_search` defers the schemas of System 1's tools behind `ToolSearch`, so each tool's
    schema loads when System 1 first reaches for it. `always_loaded` names the `jarvis` tools
    whose schemas load with every session; a listed name absent from the run is skipped.
    `mcp_servers` are external MCP server
    entries System 1 holds beside its own tools, by name, such as the Fusion 360 add-in's
    `{"type": "http", "url": ...}`; a server that refuses connection leaves the session usable.
    `effort` is `medium` or `high`. `thinking` is `adaptive` or `disabled`. `connection_line`
    lists the lines spoken when the connection to Claude drops; `{owner}` stands for the owner's
    name.
    """

    effort: SelfEffort
    connection_line: list[str]
    thinking: Thinking
    warm_at_start: bool
    read_files: bool = True
    tool_search: bool
    always_loaded: list[str]
    mcp_servers: dict[str, dict[str, Any]]
    carry_verbatim: int
    handover_at: int
    force_at: int
    context_window: int
    summary_budget_usd: PositiveFloat
    exchange_budget_usd: PositiveFloat

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.carry_verbatim < self.handover_at < self.force_at < self.context_window:
            raise ValueError(
                "responder needs carry_verbatim < handover_at < force_at < context_window, got "
                f"{self.carry_verbatim}, {self.handover_at}, {self.force_at}, "
                f"{self.context_window}"
            )
        return self
