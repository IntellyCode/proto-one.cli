from jarvis.personality.core_character import CoreCharacter
from tests.fakes.owner import owner


def write_preset(path, essay: str) -> None:
    path.write_text(f"---\naliases: [Ava]\n---\n# Mine\n\n{essay}")


def test_text_fills_the_placeholders_and_source_keeps_them(tmp_path):
    path = tmp_path / "mine.md"
    write_preset(path, "I am {name}. I listen to {owner}.\n")
    core = CoreCharacter(path, owner(), "Ada")
    assert core.text() == f"I am Ada. I listen to {owner().label}."
    assert core.source() == "I am {name}. I listen to {owner}."


def test_edits_reach_the_next_read(tmp_path):
    path = tmp_path / "mine.md"
    write_preset(path, "Calm.\n")
    core = CoreCharacter(path, owner(), "Jarvis")
    write_preset(path, "Brisk.\n")
    assert core.text() == "Brisk."
