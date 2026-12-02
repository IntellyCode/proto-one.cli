from jarvis.config.personality_config import PersonalityConfig
from jarvis.personality.personality import Personality
from tests.fakes.owner import owner


class FakeMemoryStore:
    """The memory attributes `Personality` reads, each a plain placeholder."""

    def __init__(self):
        self.turns = object()
        self.conversations = object()
        self.heartbeats = object()
        self.memories = object()
        self.personality = object()
        self.embedder = object()


def test_the_core_essay_comes_from_the_configured_preset(base_config, tmp_path):
    preset = tmp_path / "presets" / "ada.md"
    preset.parent.mkdir(parents=True)
    preset.write_text("---\naliases: [Ava]\n---\n# Ada\n\nI am {name}.\nCalm.\n")
    paths = base_config.paths.model_copy(update={"config_dir": tmp_path})
    config = base_config.model_copy(
        update={"paths": paths, "personality": PersonalityConfig(preset="ada")}
    )
    personality = Personality(config, FakeMemoryStore(), owner())
    assert personality.core.text() == "I am Jarvis.\nCalm."
