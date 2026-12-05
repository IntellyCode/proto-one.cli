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


def data_folder(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "memory").mkdir(parents=True)
    (data / "workspace").mkdir()
    (data / "jarvis.db").write_text("db")
    return data


def test_the_policy_closes_every_data_entry_but_the_workspace(tmp_path):
    data = data_folder(tmp_path)
    deny = build(tmp_path, ["**/.env"]).deny()
    assert deny == [
        "**/.env",
        f"{data}/jarvis.db",
        f"{data}/jarvis.db/**",
        f"{data}/memory",
        f"{data}/memory/**",
    ]
    assert not any("workspace" in pattern for pattern in deny)


def test_the_policy_adds_the_real_spelling_of_a_linked_data_folder(tmp_path):
    real = tmp_path / "real_data"
    (real / "memory").mkdir(parents=True)
    data = tmp_path / "data"
    data.symlink_to(real)
    deny = build(tmp_path).deny()
    real_spelling = os.path.realpath(data)
    assert deny == [
        f"{data}/memory",
        f"{data}/memory/**",
        f"{real_spelling}/memory",
        f"{real_spelling}/memory/**",
    ]


def test_an_entry_created_after_construction_appears_at_the_next_call(tmp_path):
    data = data_folder(tmp_path)
    policy = build(tmp_path)
    (data / "echo_dumps").mkdir()
    (data / "utterance_dumps").mkdir()
    assert f"{data}/echo_dumps/**" in policy.deny()
    assert f"{data}/utterance_dumps/**" in policy.deny()
    rules = read(policy.write("x"))["permissions"]["deny"]
    assert f"Read(//{str(data)[1:]}/echo_dumps/**)" in rules
    assert f"Read(//{str(data)[1:]}/utterance_dumps/**)" in rules


def test_the_settings_file_denies_the_entries_and_names_no_workspace_rule(tmp_path):
    data = data_folder(tmp_path)
    rules = read(build(tmp_path).write("x"))["permissions"]["deny"]
    assert f"Read(//{str(data)[1:]}/memory/**)" in rules
    assert f"Edit(//{str(data)[1:]}/jarvis.db)" in rules
    assert not any("workspace" in rule for rule in rules)


def test_the_settings_file_holds_no_rule_for_the_bare_data_folder_or_the_workspace(tmp_path):
    data = data_folder(tmp_path)
    (data / "workspace" / "sub").mkdir()
    rules = read(build(tmp_path).write("x"))["permissions"]["deny"]
    bare = str(data)[1:]
    for tool in ("Read", "Edit"):
        assert f"{tool}(//{bare})" not in rules
        assert f"{tool}(//{bare}/**)" not in rules
    assert not any(f"//{bare}/workspace" in rule for rule in rules)
    assert all(f"//{bare}/" in rule or "osascript" in rule or "shortcuts" in rule for rule in rules)
