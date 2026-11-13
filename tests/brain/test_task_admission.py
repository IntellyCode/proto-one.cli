from pathlib import Path

import pytest

from jarvis.brain.task_admission import TaskAdmission

OWNER_LINE = "Writing tasks need the owner's own request; this one runs read-only."
SAFE_LINE = "Writing tasks need claude.permissions auto; this one runs read-only."


def folder(tmp_path: Path) -> Path:
    root = tmp_path / "folder"
    root.mkdir()
    return root


def test_a_folder_outside_the_root_and_the_trusted_folders_is_refused(tmp_path: Path):
    with pytest.raises(ValueError) as error:
        TaskAdmission(folder(tmp_path), [], True).admit(None, ["/etc"], owner=True)
    assert str(error.value) == (
        "These folders lie outside your folder and the trusted folders: /etc. "
        "Name folders inside them and start the task again."
    )


def test_a_symlink_out_of_the_root_is_refused(tmp_path: Path):
    root = folder(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(ValueError):
        TaskAdmission(root, [], True).admit(None, [str(root / "link")], owner=True)


def test_an_owner_request_in_auto_gets_its_writes(tmp_path: Path):
    root = folder(tmp_path)
    trusted = tmp_path / "trusted"
    trusted.mkdir()
    cwd = root / "work"
    cwd.mkdir()
    writes = [str(cwd), str(trusted)]
    assert TaskAdmission(root, [trusted], True).admit(str(cwd), writes, owner=True) == (
        str(cwd),
        writes,
        None,
    )


def test_a_guest_request_runs_read_only_with_the_line(tmp_path: Path):
    root = folder(tmp_path)
    assert TaskAdmission(root, [], True).admit(None, [str(root)], owner=False) == (
        str(root.resolve()),
        [],
        OWNER_LINE,
    )


def test_safe_mode_runs_read_only_with_the_line(tmp_path: Path):
    root = folder(tmp_path)
    assert TaskAdmission(root, [], False).admit(None, [str(root)], owner=True) == (
        str(root.resolve()),
        [],
        SAFE_LINE,
    )


def test_no_cwd_is_the_root(tmp_path: Path):
    root = folder(tmp_path)
    assert TaskAdmission(root, [], True).admit(None, [], owner=False) == (
        str(root.resolve()),
        [],
        None,
    )
