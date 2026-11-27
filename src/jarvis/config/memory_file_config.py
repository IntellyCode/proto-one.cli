from pydantic import BaseModel, PositiveFloat, PositiveInt


class MemoryFileConfig(BaseModel):
    """The owner's memory file and the pass that keeps it and the owner's skills.

    `<data_dir>/memory/MEMORY.md` holds everything Jarvis remembers, and every System 1 session
    prompt holds it whole. The pass creates skills in `<skills.owner_plugin_dir>/skills`, the folder
    every session loads, and records the ones it created in `<data_dir>/memory/skills.json`.
    With `enabled`, the memory pass runs on the `memory` role at
    shutdown, at each handover and at a normal start, over the latest `max_turns` turns since its
    last run; start runs it in the background and shutdown waits `shutdown_timeout_s` seconds, a
    guard against a hung connection. `max_chars` is the guard on the memory file's size: a pass
    result over it is refused. `budget_usd` caps one pass session in USD.
    """

    enabled: bool
    shutdown_timeout_s: PositiveFloat
    max_chars: PositiveInt
    max_turns: PositiveInt
    budget_usd: PositiveFloat
