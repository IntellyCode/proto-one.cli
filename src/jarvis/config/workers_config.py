from pydantic import BaseModel, PositiveFloat, PositiveInt

from jarvis.config.paths_config import AbsolutePath
from jarvis.contracts.literals import Effort


class WorkersConfig(BaseModel):
    """Worker concurrency, per-effort budgets, web access and idle times.

    `max_budget_usd` caps one worker session per effort in USD; `escalation_budget_usd` caps one
    escalation session. `trusted_folders` lists the extra folders whose project settings and
    CLAUDE.md files load.
    `idle_close_s` is the idle time after which a worker session closes. `held_close_s` is the
    idle time after which the session of a held `on_ask` result closes. `quiet_s` is the silence
    after which a running worker is reported quiet. `view_entries` is the number of entries of
    each worker's stream the worker view keeps.
    """

    max_concurrent: int
    max_budget_usd: dict[Effort, PositiveFloat]
    allow_web: bool
    escalation_budget_usd: PositiveFloat
    trusted_folders: list[AbsolutePath] = []
    idle_close_s: PositiveFloat
    held_close_s: PositiveFloat = 3600.0
    quiet_s: PositiveFloat
    view_entries: PositiveInt
