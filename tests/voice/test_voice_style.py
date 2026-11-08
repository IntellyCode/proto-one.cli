from pathlib import Path

from jarvis.contracts import Trait
from jarvis.personality.core_character import CoreCharacter
from jarvis.voice.voice_style import VoiceStyle

CORE = "## What I am\nA companion.\n\n## Voice\nShort sentences. No filler.\n"


class Store:
    """Stand-in for `PersonalityStore` that returns a fixed trait list."""

    def __init__(self, traits: list[Trait]):
        self._traits = traits

    async def traits(self, stages: list[str]) -> list[Trait]:
        """Returns the traits in `stages`."""
        return [trait for trait in self._traits if trait.stage in stages]


def trait(trait_id: str, family: str, text: str, strength: float, stage: str, ts: float) -> Trait:
    return Trait(
        trait_id=trait_id,
        family=family,
        text=text,
        example=None,
        strength=strength,
        stage=stage,
        origin="evolved",
        version=1,
        first_ts=ts,
        last_support_ts=None,
        cooldown_until=None,
        lp_score=None,
        attempts=None,
        landed=None,
        created_ts=ts,
        updated_ts=ts,
    )


def style(tmp_path: Path, traits: list[Trait], items: int = 2) -> VoiceStyle:
    path = tmp_path / "core.md"
    path.write_text(CORE)
    return VoiceStyle(Store(traits), CoreCharacter(path), items)


async def test_the_core_voice_holds_the_block_without_voice_traits(tmp_path: Path):
    core_only = style(
        tmp_path,
        [trait("TR-1", "habit", "I lean on a dry aside.", 0.9, "active", 1.0)],
    )
    assert await core_only.text() == "Short sentences. No filler."


async def test_the_strongest_voice_traits_follow_the_core_voice(tmp_path: Path):
    instance = style(
        tmp_path,
        [
            trait("TR-1", "voice", "I say actually when I change course.", 0.4, "active", 1.0),
            trait("TR-2", "voice", "I keep asides to a breath.", 0.8, "active", 2.0),
            trait("TR-3", "voice", "I open with a plain fact.", 0.6, "seed", 3.0),
            trait("TR-4", "habit", "I lean on a dry aside.", 0.9, "active", 4.0),
        ],
        items=2,
    )
    assert await instance.text() == (
        "Short sentences. No filler.\n"
        "- I keep asides to a breath.\n"
        "- I open with a plain fact."
    )


async def test_a_retired_voice_trait_stays_out(tmp_path: Path):
    instance = style(
        tmp_path,
        [trait("TR-1", "voice", "I say actually when I change course.", 0.9, "retired", 1.0)],
    )
    assert await instance.text() == "Short sentences. No filler."
