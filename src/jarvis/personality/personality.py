from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.preset import preset_path
from jarvis.personality.time_sense import TimeSense


class Personality:
    """Who Jarvis is and what time it is, read-only over the memory store.

    `core` is the owner's character essay and `time` the clock in words. The owner's name comes
    from `owner`.
    """

    def __init__(self, config: JarvisConfig, memory: MemoryStore, owner: OwnerName) -> None:
        self.core = CoreCharacter(
            preset_path(config.paths.config_dir, config.personality.preset),
            owner,
            config.listen.name,
        )
        self.time = TimeSense(memory.turns, memory.conversations, config.time.timezone, owner)
