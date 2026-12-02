from pathlib import Path

from jarvis.brain.core_layers import MEMORY_HEADING, CoreLayers
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.memory.merged_memory import MergedMemory
from jarvis.personality import Personality
from jarvis.skills.skills import Skills
from tests.fakes.owner import owner
from tests.memory.samples import memory_file


async def test_the_enclave_is_the_whole_essay_with_its_placeholders_filled(
    config, memory, tmp_path
):
    personality = Personality(config, memory, owner())
    folder = MemoryFolder(tmp_path / "memory", tmp_path / "skills", 400)
    merged = MergedMemory(folder, tmp_path / "preferences.md")
    enclave = CoreLayers(personality, merged, Skills(Path("/absent"), None)).enclave()
    assert enclave == personality.core.text()
    assert enclave.startswith("I am Jarvis. I work beside Alex on his Mac")
    assert "{owner}" not in enclave and "{name}" not in enclave


async def test_the_memory_layer_is_the_whole_file_under_its_heading(config, memory, tmp_path):
    folder = MemoryFolder(tmp_path / "memory", tmp_path / "skills", 400)
    merged = MergedMemory(folder, tmp_path / "preferences.md")
    layers = CoreLayers(Personality(config, memory, owner()), merged, Skills(Path("/absent"), None))
    assert layers.memory() is None
    folder.write({"MEMORY.md": memory_file()}, set())
    assert layers.memory() == f"{MEMORY_HEADING}\n\n{memory_file().strip()}"
