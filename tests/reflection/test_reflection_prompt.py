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


def make(tmp_path: Path) -> ReflectionPrompt:
    library = PromptLibrary(PROMPTS, tmp_path / "run", owner())
    return ReflectionPrompt(
        library, lambda: "CONSTITUTION", blocks, StubCalibration(), tmp_path / "run"
    )


async def test_the_file_holds_constitution_paradigm_role_and_blocks_in_order(tmp_path: Path):
    path = await make(tmp_path).write("reflect-1", None, [])
    text = path.read_text()
    assert path.is_absolute() and path.parent == tmp_path / "run" / "reflect"
    order = [
        text.index("CONSTITUTION"),
        text.index("### Lines"),
        text.index("You are Jarvis's reflection"),
        text.index("## What you do"),
        text.index("[Core]: a principle"),
        text.index("## What Denis told you about your judgement"),
        text.index("## Your calibration"),
    ]
    assert order == sorted(order)
    assert "{owner}" not in text and "## This conversation so far" not in text


async def test_a_continued_session_carries_the_summary_and_the_lines(tmp_path: Path):
    path = await make(tmp_path).write("reflect-2", "They met.", ["[Person: Denis]: Hi."])
    text = path.read_text()
    assert text.endswith("Most recently, word for word:\n[Person: Denis]: Hi.\n")
    assert "Earlier, in summary:\nThey met." in text


async def test_the_file_carries_no_index_line(tmp_path: Path):
    path = await make(tmp_path).write("reflect-3", None, [])
    text = path.read_text()
    assert "[Core]: a principle" in text
    assert "[Index]:" not in text
