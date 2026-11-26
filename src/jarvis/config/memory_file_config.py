from pydantic import BaseModel, PositiveFloat, PositiveInt

from jarvis.config.sessions_config import HomePath


class MemoryFileConfig(BaseModel):
    """The owner's memory file, the shared skills folder and the pass that keeps both.

    `<data_dir>/memory/MEMORY.md` holds everything Jarvis remembers, and every System 1 session
    prompt holds it whole. `skills_dir` is the Claude Code skills folder every Claude Code session
    shares; the pass creates skills there and records the ones it created in
    `<data_dir>/memory/skills.json`. With `enabled`, the memory pass runs on the `memory` role at
    shutdown, at each handover and at start, over the latest `max_turns` turns since its last run;
    start waits `start_timeout_s` seconds for it and shutdown `shutdown_timeout_s` seconds.
    `max_chars` caps the memory file and `budget_usd` one pass session in USD.
    """

    enabled: bool
    skills_dir: HomePath
    start_timeout_s: PositiveFloat
    shutdown_timeout_s: PositiveFloat
    max_chars: PositiveInt
    max_turns: PositiveInt
    budget_usd: PositiveFloat
