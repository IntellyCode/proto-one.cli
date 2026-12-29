from pathlib import Path

import pytest

from jarvis.config import ConfigError
from jarvis.mac_mcp.mac_mcp_config import MacMcpConfig


def test_the_defaults_switch_every_app_on_except_chrome_and_screen():
    config = MacMcpConfig.load(None)
    assert config.automation.mail and config.automation.terminal
    assert not config.automation.chrome and not config.automation.screen
    assert config.read_folders == [Path.home()]


def test_a_file_changes_only_the_keys_it_names(tmp_path: Path):
    path = tmp_path / "config.yaml"
    path.write_text("owner: Alex\nwrite_folders: [~/Work]\nautomation:\n  mail: false\n")
    config = MacMcpConfig.load(path)
    assert config.owner == "Alex"
    assert config.write_folders == [Path.home() / "Work"]
    assert not config.automation.mail and config.automation.safari


def test_a_removed_key_is_named_and_ignored(tmp_path: Path):
    path = tmp_path / "config.yaml"
    path.write_text("automation:\n  poll_s: 0.5\n")
    [notice] = MacMcpConfig.load(path).notices
    assert notice.startswith(f"{path}: automation.poll_s is ignored:")


def test_an_unknown_key_is_refused_with_the_nearest_one(tmp_path: Path):
    path = tmp_path / "config.yaml"
    path.write_text("write_folder: [~/Work]\n")
    with pytest.raises(
        ConfigError, match="unknown setting write_folder; did you mean write_folders"
    ):
        MacMcpConfig.load(path)
