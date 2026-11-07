from jarvis.memory.personality_store import PersonalityStore
from jarvis.personality.core_character import CoreCharacter

STAGES = ["seed", "active"]
FAMILIES = ("habit", "taste_writing")


class VoiceTraits:
    """Jarvis's current verbal habits and voice, as prompt lines for the Haiku voice.

    The lines are the `items` strongest traits of the `habit` and `taste_writing` families at
    stage `seed` or `active`, one `- <text>` line each, read fresh on every call. With none in
    play, the text is the `Voice` section of `core.md`.
    """

    def __init__(self, store: PersonalityStore, core: CoreCharacter, items: int):
        self._store = store
        self._core = core
        self._items = items

    async def text(self) -> str:
        """Returns the voice lines."""
        traits = [trait for trait in await self._store.traits(STAGES) if trait.family in FAMILIES]
        strongest = sorted(traits, key=lambda trait: -trait.strength)[: self._items]
        if not strongest:
            return self._core.section("Voice")
        return "\n".join(f"- {trait.text}" for trait in strongest)
