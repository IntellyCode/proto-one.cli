from pathlib import Path

from jarvis.memory.memory_folder import MemoryFolder
from jarvis.memory.merged_memory import OPENING, MergedMemory

DEFAULTS = "## Standing preferences\n- when muting: say nothing.\n- when drafting: short subject.\n"


def folder(root: Path, memory: str | None) -> MemoryFolder:
    if memory is not None:
        (root / "MEMORY.md").write_text(memory)
    return MemoryFolder(root, root / "skills", 10_000)


def test_an_owner_line_follows_the_default_of_its_scope(tmp_path):
    memory = (
        "# Me\n\n## Facts\n- Likes tea.\n\n## Standing preferences\n"
        "- When muting: keep the microphone open.\n\n## Recent\n- Yesterday.\n"
    )
    defaults = tmp_path / "preferences.md"
    defaults.write_text(DEFAULTS)
    text = MergedMemory(folder(tmp_path, memory), defaults).text()
    default = text.index("- when muting: say nothing.")
    assert default < text.index("- When muting: keep the microphone open.")
    assert text.index("- When muting: keep the microphone open.") < text.index(
        "- when drafting: short subject."
    )
    assert text.index("- when drafting: short subject.") < text.index("## Recent")
    assert text.index("## Standing preferences") < default


def test_an_empty_memory_returns_the_opening_and_the_defaults(tmp_path):
    defaults = tmp_path / "preferences.md"
    defaults.write_text(DEFAULTS)
    text = MergedMemory(folder(tmp_path, None), defaults).text()
    assert text == (
        f"## Standing preferences\n{OPENING}\n"
        "- when muting: say nothing.\n- when drafting: short subject."
    )


def test_an_owner_line_without_a_default_follows_the_defaults(tmp_path):
    memory = "# Me\n\n## Standing preferences\n- In letters: use the first name.\n"
    defaults = tmp_path / "preferences.md"
    defaults.write_text(DEFAULTS)
    text = MergedMemory(folder(tmp_path, memory), defaults).text()
    assert text.index("- when drafting: short subject.") < text.index(
        "- In letters: use the first name."
    )


def test_a_memory_without_default_lines_is_returned_as_it_is(tmp_path):
    memory = "# Me\n\n## Facts\n- Likes tea.\n"
    text = MergedMemory(folder(tmp_path, memory), tmp_path / "absent.md").text()
    assert text == memory.strip()
