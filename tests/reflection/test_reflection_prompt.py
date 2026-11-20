from pathlib import Path

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.reflection.reflection_prompt import ReflectionPrompt
from tests.fakes.owner import owner

PROMPTS = Path(__file__).parents[2] / "config" / "prompts"


async def blocks() -> list[str]:
    """Returns the learned part."""
    return ["[Core]: a principle"]


class StubCalibration:
    """`Calibration` stand-in returning two fixed parts."""

    async def blocks(self) -> list[str]:
        """Returns the two parts."""
        return ["## What Denis told you about your judgement\n- a rule", "## Your calibration\nbar"]


class StubSkills:
    """`Skills` stand-in with a fixed menu."""

    def menu(self) -> str:
        """Returns the menu."""
        return "## My skills\n- probe-skill: probes."


def make(tmp_path: Path, skills=None) -> ReflectionPrompt:
    library = PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis")
    return ReflectionPrompt(
        library, lambda: "CONSTITUTION", blocks, StubCalibration(), tmp_path / "run", skills
    )


async def test_a_continued_session_carries_the_summary_and_the_lines(tmp_path: Path):
    path = await make(tmp_path).write("reflect-2", "They met.", ["[Person: Denis]: Hi."])
    text = path.read_text()
    assert text.endswith("Most recently, word for word:\n[Person: Denis]: Hi.\n")
    assert "Earlier, in summary:\nThey met." in text


async def test_the_prompt_holds_the_skills_menu_before_the_learned_part(tmp_path: Path):
    path = await make(tmp_path, StubSkills()).write("reflect-3", None, [])
    text = path.read_text()
    assert text.index("- probe-skill: probes.") < text.index("[Core]: a principle")
    plain = await make(tmp_path).write("reflect-4", None, [])
    assert "- probe-skill" not in plain.read_text()
