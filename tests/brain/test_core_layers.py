from jarvis.brain.core_layers import CoreLayers
from jarvis.personality import Personality
from tests.fakes.owner import owner


async def test_the_enclave_is_the_whole_essay_with_its_placeholders_filled(config, memory):
    personality = Personality(config, memory, owner())
    enclave = CoreLayers(personality).enclave()
    assert enclave == personality.core.text()
    assert enclave.startswith("I am Jarvis, and the thing I care about most")
    assert "{owner}" not in enclave and "{name}" not in enclave
