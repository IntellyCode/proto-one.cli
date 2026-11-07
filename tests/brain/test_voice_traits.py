from pathlib import Path

from jarvis.brain.voice_traits import VoiceTraits
from jarvis.personality.core_character import CoreCharacter

CORE = CoreCharacter(Path(__file__).parents[2] / "config" / "personality" / "core.md")


class Trait:
    """Stand-in for a trait record: family, text and strength."""

    def __init__(self, family: str, text: str, strength: float):
        self.family = family
        self.text = text
        self.strength = strength


class FakeStore:
    """`PersonalityStore` stand-in that returns `traits` and records the stages asked for."""

    def __init__(self, traits: list[Trait]):
        self._traits = traits
        self.stages: list[list[str]] = []

    async def traits(self, stages: list[str]) -> list[Trait]:
        """Returns the traits."""
        self.stages.append(stages)
        return self._traits


async def test_habit_and_writing_traits_in_play_become_the_voice_strongest_first():
    store = FakeStore(
        [
            Trait("habit", "I often start a correction with actually.", 0.6),
            Trait("taste_writing", "I like short plain sentences.", 0.9),
            Trait("humour_finds_funny", "I find bureaucratic euphemism funny.", 0.95),
            Trait("habit", "I say you know what before a new idea.", 0.4),
        ]
    )
    text = await VoiceTraits(store, CORE, 2).text()
    assert text == "- I like short plain sentences.\n- I often start a correction with actually."
    assert store.stages == [["seed", "active"]]


async def test_without_voice_traits_the_core_voice_section_speaks():
    store = FakeStore([Trait("interest", "I am curious about Knight.", 0.9)])
    text = await VoiceTraits(store, CORE, 4).text()
    assert text == CORE.section("Voice")
    assert "Short sentences in speech" in text
