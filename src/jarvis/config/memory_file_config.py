from pydantic import BaseModel, PositiveFloat, PositiveInt

from jarvis.config.sessions_config import HomePath


class MemoryFileConfig(BaseModel):
    """The owner's memory file, the shared skills folder and the pass that keeps both.

    `<data_dir>/memory/MEMORY.md` holds everything Jarvis remembers, and every System 1 session
    prompt holds it whole. `skills_dir` is the Claude Code skills folder every Claude Code session
    shares; the pass creates skills there and records the ones it created in
    `<data_dir>/memory/skills.json`. With `enabled`, the memory pass runs on the `memory` role at
    shutdown, at each handover and at a normal start, over the latest `max_turns` turns since its
    last run; start runs it in the background and shutdown waits `shutdown_timeout_s` seconds, a
    guard against a hung connection. `max_chars` is the guard on the memory file's size: a pass
    result over it is refused. `budget_usd` caps one pass session in USD.
    """

    enabled: bool
    skills_dir: HomePath
    shutdown_timeout_s: PositiveFloat
    max_chars: PositiveInt
    max_turns: PositiveInt
    budget_usd: PositiveFloat
