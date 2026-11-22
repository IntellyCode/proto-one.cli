from jarvis.personality.core_character import CoreCharacter
from tests.fakes.owner import owner


def test_text_fills_the_placeholders_and_source_keeps_them(tmp_path):
    path = tmp_path / "core.md"
    path.write_text("I am {name}. I listen to {owner}.\n")
    core = CoreCharacter(path, owner(), "Ada")
    assert core.text() == f"I am Ada. I listen to {owner().label}."
    assert core.source() == "I am {name}. I listen to {owner}."


def test_edits_reach_the_next_read(tmp_path):
    path = tmp_path / "core.md"
    path.write_text("Calm.\n")
    core = CoreCharacter(path, owner(), "Jarvis")
    path.write_text("Brisk.\n")
    assert core.text() == "Brisk."
