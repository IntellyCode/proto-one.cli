from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.character_block import CharacterBlock
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.self_model import SelfModel
from jarvis.personality.time_sense import TimeSense


class Personality:
    """Who Jarvis is and what time it is, read-only over the memory store.

    `core` is the owner's character essay, `time` the clock in words, `self_model` the owner's
    principles and candidates scoped to a task, and `character` the evolving traits. The owner's
    name comes from `owner`.
    """

    def __init__(self, config: JarvisConfig, memory: MemoryStore, owner: OwnerName) -> None:
        self.core = CoreCharacter(
            config.paths.config_dir / "personality" / "core.md", owner, config.listen.name
        )
        self.time = TimeSense(
            memory.turns, memory.conversations, memory.heartbeats, config.time.timezone, owner
        )
        self.self_model = SelfModel(memory.memories, self.time)
        self.character = CharacterBlock(
            memory.personality, memory.embedder, config.character, owner
        )
