import json
import os
from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.sdk.worker_policy import WorkerPolicy

CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))


def build(
    tmp_path: Path,
    deny: list[str] | None = None,
    data_dir: Path | None = None,
    config_dir: Path | None = None,
) -> WorkerPolicy:
    access = AccessConfig(deny_read=deny or [])
    paths = CONFIG.paths.model_copy(
        update={
            "data_dir": data_dir or tmp_path / "data",
            "config_dir": config_dir or tmp_path / "repo" / "config",
        }
    )
    return WorkerPolicy(access, paths, tmp_path)


@pytest.fixture
def policy(tmp_path):
    return build(tmp_path, ["~/.ssh/**", "**/.env"])


def read(path: Path) -> dict:
    return json.loads(path.read_text())


def test_the_file_holds_a_read_and_an_edit_rule_per_pattern(tmp_path):
    policy = build(tmp_path, ["~/.ssh/**", "**/.env"])
    rules = read(policy.write("read"))["permissions"]["deny"]
    home = Path.home().as_posix()
    absolute = f"//{home[1:]}/.ssh/**"
    assert rules[:4] == [
        f"Read({absolute})",
        f"Edit({absolute})",
        "Read(**/.env)",
        "Edit(**/.env)",
    ]
    assert len(rules) == 2 * len(policy.deny()) + 2


def test_osascript_and_shortcuts_are_denied_for_bash(policy):
    rules = read(policy.write("read"))["permissions"]["deny"]
    assert "Bash(osascript:*)" in rules
    assert "Bash(shortcuts:*)" in rules


def test_the_file_is_private(policy):
    path = policy.write("read")
    assert path.stat().st_mode & 0o777 == 0o600


def test_the_policy_closes_the_whole_data_folder(tmp_path):
    policy = build(tmp_path, ["**/.env"])
    data = tmp_path / "data"
    assert str(data) in policy.deny()
    assert f"{data}/**" in policy.deny()
    real = tmp_path / "real_data"
    real.mkdir()
    data.symlink_to(real)
    linked = build(tmp_path, ["**/.env"])
    real_spelling = os.path.realpath(data)
    assert linked.deny()[-4:] == [
        str(data),
        f"{data}/**",
        real_spelling,
        f"{real_spelling}/**",
    ]
    assert not any(
        word in pattern
        for pattern in linked.deny()
        for word in ("jarvis.db", "backups", "local.yaml")
    )


def test_the_settings_file_denies_reads_in_the_data_folder(tmp_path):
    policy = build(tmp_path)
    rules = read(policy.write("x"))["permissions"]["deny"]
    data = tmp_path / "data"
    assert f"Read(//{str(data)[1:]}/**)" in rules
