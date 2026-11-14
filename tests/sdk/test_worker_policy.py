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
    return WorkerPolicy(access, CONFIG.workers, paths, tmp_path)


@pytest.fixture
def policy(tmp_path):
    return build(tmp_path, ["~/.ssh/**", "**/.env"])


def read(path: Path) -> dict:
    return json.loads(path.read_text())


def test_the_file_holds_a_read_and_an_edit_rule_per_pattern(tmp_path):
    policy = build(tmp_path, ["~/.ssh/**", "**/.env"])
    rules = read(policy.write("read", writes=False))["permissions"]["deny"]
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
    rules = read(policy.write("read", writes=False))["permissions"]["deny"]
    assert "Bash(osascript:*)" in rules
    assert "Bash(shortcuts:*)" in rules


def test_a_writing_worker_gets_no_sandbox(tmp_path):
    document = read(build(tmp_path).write("K-1", writes=True))
    assert "sandbox" not in document


def test_a_read_only_worker_gets_none(tmp_path):
    document = read(build(tmp_path).write("read", writes=False))
    assert "sandbox" not in document


def test_the_file_is_private(policy):
    path = policy.write("read", writes=False)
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
    rules = read(policy.write("x", writes=False))["permissions"]["deny"]
    data = tmp_path / "data"
    assert f"Read(//{str(data)[1:]}/**)" in rules


def test_trusted_names_the_repository_first(tmp_path):
    access = AccessConfig(deny_read=[])
    workers = CONFIG.workers.model_copy(update={"trusted_folders": [tmp_path / "other"]})
    paths = CONFIG.paths.model_copy(
        update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "repo" / "config"}
    )
    policy = WorkerPolicy(access, workers, paths, tmp_path)
    assert policy.trusted() == [tmp_path / "repo", tmp_path / "other"]


def test_a_task_writing_in_jarvis_may_read_its_data(tmp_path):
    repo = tmp_path / "jarvis"
    data = repo / "data"
    data.mkdir(parents=True)
    policy = build(tmp_path, ["**/.env"], data_dir=data, config_dir=repo / "config")
    rules = read(policy.write("K-1", writes=True, jarvis=True))["permissions"]["deny"]
    assert policy.deny(jarvis=True) == ["**/.env"]
    assert not any("data" in rule for rule in rules)
    ordinary = read(policy.write("K-2", writes=True))["permissions"]["deny"]
    assert str(data) in policy.deny()
    assert f"{data}/**" in policy.deny()
    assert any(str(data) in rule for rule in ordinary)
