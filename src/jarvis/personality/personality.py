from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.character_block import CharacterBlock
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.scope_tagger import ScopeTagger
from jarvis.personality.self_model import SelfModel
from jarvis.personality.time_sense import TimeSense


class Personality:
    """Who Jarvis is and what time it is, read-only over the memory store.

    `core` is the owner's character sheet, `time` the clock in words, `scope` the turn tagger,
    `self_model` the owner's principles and candidates scoped to a turn or task, and `character`
    the evolving traits. The owner's name comes from `owner`.
    """

    def __init__(self, config: JarvisConfig, memory: MemoryStore, owner: OwnerName):
        self.core = CoreCharacter(config.paths.config_dir / "personality" / "core.md")
        self.time = TimeSense(
            memory.turns, memory.conversations, memory.heartbeats, config.time.timezone, owner
        )
        self.scope = ScopeTagger(self.time)
        self.self_model = SelfModel(memory.memories, self.time)
        self.character = CharacterBlock(
            memory.personality, memory.embedder, config.character, owner
        )
