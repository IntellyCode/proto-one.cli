from pathlib import Path

from jarvis.brain.core_layers import CoreLayers
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.personality import Personality
from jarvis.personality.standing_sections import MEMORY_OPENING, StandingSections
from jarvis.skills.skills import Skills
from tests.fakes.owner import owner
from tests.memory.samples import memory_file


def layers(config, memory, tmp_path: Path) -> CoreLayers:
    folder = MemoryFolder(tmp_path / "memory", tmp_path / "skills", 400)
    standing = StandingSections(folder, tmp_path / "preferences.md", owner())
    return CoreLayers(
        Personality(config, memory, owner()), standing, Skills(Path("/absent"), None)
    )


async def test_the_enclave_is_the_whole_essay_with_its_placeholders_filled(
    config, memory, tmp_path
):
    enclave = layers(config, memory, tmp_path).enclave()
    assert enclave == Personality(config, memory, owner()).core.text()
    assert enclave.startswith("I am Jarvis. I work beside Alex on his Mac")
    assert "{owner}" not in enclave and "{name}" not in enclave


async def test_the_standing_sections_are_absent_while_both_files_are_empty(
    config, memory, tmp_path
):
    assert layers(config, memory, tmp_path).standing() is None


async def test_the_standing_sections_hold_the_defaults_then_the_memory_file_whole(
    config, memory, tmp_path
):
    (tmp_path / "preferences.md").write_text("- when muting: say nothing.\n")
    folder = MemoryFolder(tmp_path / "memory", tmp_path / "skills", 400)
    folder.write({"MEMORY.md": memory_file()}, set())
    assert layers(config, memory, tmp_path).standing() == (
        "# How you speak and act by default\n\n- when muting: say nothing.\n\n"
        f"# What you remember about Alex\n\n{MEMORY_OPENING}\n\n{memory_file().strip()}"
    )
