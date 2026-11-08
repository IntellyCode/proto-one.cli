from jarvis.memory.personality_store import PersonalityStore
from jarvis.personality.core_character import CoreCharacter

STAGES = ["seed", "active"]


class VoiceStyle:
    """Jarvis's speaking style as prompt lines, read from the character store on every call.

    The block is the `Voice` section of `core.md` followed by the strongest `items` traits of the
    `voice` family at stage `seed` or `active`, one `- <text>` line each. The traits carry the
    owner's corrections and the weekly character pass's revisions.
    """

    def __init__(self, store: PersonalityStore, core: CoreCharacter, items: int):
        self._store = store
        self._core = core
        self._items = items

    async def text(self) -> str:
        """Returns the core voice and the strongest voice traits."""
        traits = [trait for trait in await self._store.traits(STAGES) if trait.family == "voice"]
        strongest = sorted(traits, key=lambda trait: -trait.strength)[: self._items]
        voice = self._core.section("Voice")
        if not strongest:
            return voice
        return "\n".join([voice, *(f"- {trait.text}" for trait in strongest)])
