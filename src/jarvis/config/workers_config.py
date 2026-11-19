from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, PositiveFloat, PositiveInt, field_validator, model_validator

from jarvis.config.paths_config import AbsolutePath
from jarvis.contracts.literals import Effort, WorkerModel


class WorkersConfig(BaseModel):
    """Worker concurrency, per-effort budgets, web access, idle times and companion limits.

    `max_budget_usd` caps one worker session per effort in USD; `escalation_budget_usd` caps one
    escalation session. `trusted_folders` lists the extra folders whose project settings and
    CLAUDE.md files load. `tool_search` opens each worker session with its tool schemas deferred
    behind `ToolSearch`.
    `plugin_dir` is the owner's Claude Code plugin root, an existing directory holding a `skills`
    folder; every worker session loads the plugin, and its `skills` folder is the owner's skills.
    The owner fills the root himself: `skills` (a folder or a symlink to one) and any other
    plugin parts, with `.claude-plugin/plugin.json` optional. None leaves the workers' skill
    list empty and loads no plugin.
    `idle_close_s` is the idle time after which a worker session closes. `held_close_s` is the
    idle time after which the session of a held `on_ask` result closes. `quiet_s` is the silence
    after which a running worker is reported quiet. `view_entries` is the number of entries of
    each worker's stream the worker view keeps. `persistent_idle_s` is the quiet time after which
    a companion ends; `never` keeps it until it is ended. `persistent_model` is the model a
    companion runs on when its start names `opus`. `persistent_budget_usd` caps one companion
    session in USD. `carry_verbatim`, `handover_at`, `force_at` and `context_window` are a
    companion's rolling context in tokens, with
    `carry_verbatim < handover_at < force_at < context_window`.
    """

    max_concurrent: int
    max_budget_usd: dict[Effort, PositiveFloat]
    allow_web: bool
    tool_search: bool
    escalation_budget_usd: PositiveFloat
    trusted_folders: list[AbsolutePath] = []
    plugin_dir: AbsolutePath | None = None
    idle_close_s: PositiveFloat
    held_close_s: PositiveFloat = 3600.0
    quiet_s: PositiveFloat
    view_entries: PositiveInt
    persistent_idle_s: PositiveFloat | Literal["never"]
    persistent_model: WorkerModel
    persistent_budget_usd: PositiveFloat
    carry_verbatim: int
    handover_at: int
    force_at: int
    context_window: int

    @field_validator("plugin_dir")
    @classmethod
    def _plugin_dir_holds_skills(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "skills").is_dir():
            raise ValueError(
                f"workers.plugin_dir {value} is not a directory holding a skills folder"
            )
        return value

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.carry_verbatim < self.handover_at < self.force_at < self.context_window:
            raise ValueError(
                "workers need carry_verbatim < handover_at < force_at < context_window, got "
                f"{self.carry_verbatim}, {self.handover_at}, {self.force_at}, "
                f"{self.context_window}"
            )
        return self
