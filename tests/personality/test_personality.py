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


def test_the_core_sheet_comes_from_the_config_personality_directory(base_config, tmp_path):
    core = tmp_path / "personality" / "core.md"
    core.parent.mkdir(parents=True)
    core.write_text("# Jarvis\n\n## Voice\nCalm.")
    paths = base_config.paths.model_copy(update={"config_dir": tmp_path})
    config = base_config.model_copy(update={"paths": paths})
    personality = Personality(config, FakeMemoryStore(), owner())
    assert personality.core.text() == "# Jarvis\n\n## Voice\nCalm."
