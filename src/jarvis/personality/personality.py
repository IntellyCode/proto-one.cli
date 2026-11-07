from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.personality.character_block import CharacterBlock
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.scope_tagger import ScopeTagger
from jarvis.personality.self_model import SelfModel
from jarvis.personality.time_sense import TimeSense


class Personality:
    """Who Jarvis is and what time it is, read-only over the memory store.

    `core` is the owner's character sheet, `time` the clock in words, `scope` the turn tagger,
    `self_model` the owner's principles, candidates and stances, and `character` the evolving
    traits.
    """

    def __init__(self, config: JarvisConfig, memory: MemoryStore):
        owner = config.owner.name
        self.core = CoreCharacter(config.paths.config_dir / "personality" / "core.md")
        self.time = TimeSense(
            memory.turns, memory.conversations, memory.heartbeats, config.time.timezone, owner
        )
        self.scope = ScopeTagger(self.time)
        self.self_model = SelfModel(memory.memories, self.time, config.lessons)
        self.character = CharacterBlock(
            memory.personality, memory.embedder, config.character, owner
        )
