from pydantic import BaseModel, Field

from jarvis.contracts.literals import Effort, ModelAlias


class AgentsConfig(BaseModel):
    """Jarvis's own agents: Claude Code sessions Jarvis opens and holds for research tasks.

    At most `max_running` agents start or run at once, a guard against runaway parallelism, and
    `max_running` is the number of cores: an agent holds one core while it runs and for `keep_s`
    seconds after it finishes, then moves to the recent list and frees the core. Every agent runs
    on `model` at `effort`.
    With `tool_search` on, an agent's `jarvis` tool schemas load on demand through `ToolSearch`.
    `agent_read` shows the latest `read_count` entries by default, each cut to `read_chars`
    characters, and at most `read_max` entries at once.
    """

    max_running: int = Field(default=16, ge=1)
    keep_s: float = Field(default=600.0, ge=0)
    model: ModelAlias = "sonnet"
    effort: Effort = "medium"
    tool_search: bool = True
    read_count: int = Field(default=5, ge=1)
    read_max: int = Field(default=30, ge=1)
    read_chars: int = Field(default=2000, ge=1)
