from jarvis.brain.core_layers import MEMORY_HEADING, CoreLayers
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.personality import Personality
from tests.fakes.owner import owner


async def test_the_enclave_is_the_whole_essay_with_its_placeholders_filled(
    config, memory, tmp_path
):
    personality = Personality(config, memory, owner())
    folder = MemoryFolder(tmp_path / "memory", tmp_path / "skills", 100)
    enclave = CoreLayers(personality, folder).enclave()
    assert enclave == personality.core.text()
    assert enclave.startswith("I am Jarvis, and the thing I care about most")
    assert "{owner}" not in enclave and "{name}" not in enclave


async def test_the_memory_layer_is_the_whole_file_under_its_heading(config, memory, tmp_path):
    folder = MemoryFolder(tmp_path / "memory", tmp_path / "skills", 100)
    layers = CoreLayers(Personality(config, memory, owner()), folder)
    assert layers.memory() is None
    folder.write({"MEMORY.md": "# What I know about Alex\n\n- Alex drinks tea.\n"}, set())
    assert layers.memory() == f"{MEMORY_HEADING}\n\n# What I know about Alex\n\n- Alex drinks tea."
