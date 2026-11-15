from pathlib import Path

from jarvis.personality.core_character import CoreCharacter

CORE = Path(__file__).parents[2] / "config" / "personality" / "core.md"


def test_section_returns_one_section_body():
    voice = CoreCharacter(CORE).section("Voice")
    assert voice.startswith("Short sentences in speech")
    assert "##" not in voice


def test_edits_reach_the_next_read(tmp_path):
    path = tmp_path / "core.md"
    path.write_text("# Core\n\n## Voice\nCalm.\n")
    core = CoreCharacter(path)
    path.write_text("# Core\n\n## Voice\nBrisk.\n\n## Boundaries\nRead only.\n")
    assert core.section("Voice") == "Brisk."


def test_sections_of_the_core_sheet_leave_out_temperament():
    constitution = CoreCharacter(CORE).sections(["What I am", "Commitments", "Voice"])
    assert constitution.startswith("## What I am\n")
    assert "## Commitments\n" in constitution
    assert "## Temperament" not in constitution
