from pathlib import Path

from jarvis.config.sessions_config import SessionsConfig


def test_paths_expand_the_home_folder():
    config = SessionsConfig()

    assert config.registry_dir == Path.home() / ".claude" / "sessions"
    assert config.enabled is False
