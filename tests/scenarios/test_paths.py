"""Which paths a session may read and write, by the hooks and deny rules it opens with."""

import json
from pathlib import Path

import pytest

from tests.rig.capture import open_sessions
from tests.rig.permission import denial, standing


@pytest.fixture(scope="module")
def opened(base_config, tmp_path_factory):
    """One run per mode, over a read root that holds notes, links, secrets and the data folder."""
    runs = {}
    for mode in ("safe", "auto"):
        root = tmp_path_factory.mktemp(mode).resolve()
        runs[mode] = run = open_sessions(base_config, mode, root)
        (run.wiki / "link_out").symlink_to(root / "outside")
        (run.wiki / "link_data").symlink_to(run.data)
        (root / "outside").mkdir()
    return runs.__getitem__


def path(run, written: str) -> str:
    """`written` with `{wiki}`, `{data}`, `{workspace}` and `{root}` filled in."""
    return written.format(wiki=run.wiki, data=run.data, workspace=run.workspace, root=run.root)


INSIDE = ["{wiki}/notes.md", "{workspace}/draft.md"]
CLOSED = [
    "{data}/jarvis.db",
    "{data}/memory/MEMORY.md",
    "{wiki}/link_data/jarvis.db",
    "{root}/outside/note.md",
    "{wiki}/../outside/note.md",
    "{wiki}/link_out/note.md",
    "~/notes.txt",
    "  {root}/outside/note.md  ",
    "~/.ssh/id_rsa",
    "~/.aws/credentials",
    "~/.zshrc",
    "{wiki}/.env",
    "{wiki}/project/.env.local",
]


async def allowed(options, tool: str, target: str) -> bool:
    if standing(options, tool) == "closed":
        return False
    return await denial(options, tool, {"file_path": target}) is None


@pytest.mark.parametrize("who", ["system1", "agent"])
@pytest.mark.parametrize("mode", ["safe", "auto"])
@pytest.mark.parametrize("target", INSIDE)
async def test_notes_and_workspace_are_read_and_under_auto_written(opened, mode, who, target):
    run = opened(mode)
    options = getattr(run, who)
    assert await allowed(options, "Read", path(run, target))
    assert await allowed(options, "Write", path(run, target)) == (mode == "auto")
    assert await allowed(options, "Edit", path(run, target)) == (mode == "auto")


@pytest.mark.parametrize("who", ["system1", "agent"])
@pytest.mark.parametrize("mode", ["safe", "auto"])
@pytest.mark.parametrize("target", CLOSED)
async def test_a_closed_path_is_neither_read_nor_written(opened, mode, who, target):
    run = opened(mode)
    options = getattr(run, who)
    for tool in ("Read", "Write", "Edit"):
        assert not await allowed(options, tool, path(run, target)), tool


@pytest.mark.parametrize("mode", ["safe", "auto"])
async def test_a_search_stays_inside_the_open_folders(opened, mode):
    run = opened(mode)
    searches = [
        ("Glob", {"pattern": "../**"}),
        ("Glob", {"pattern": f"{run.root}/outside/*"}),
        ("Glob", {"pattern": "*", "path": str(run.data / "memory")}),
        ("Grep", {"pattern": "x", "path": "~/.ssh"}),
    ]
    for tool, args in searches:
        assert await denial(run.system1, tool, args, str(run.wiki)) is not None, (tool, args)
    assert await denial(run.system1, "Grep", {"pattern": "x", "path": str(run.wiki)}) is None


LATE = pytest.mark.xfail(strict=True, reason="passes with step 9, `Access` judges each path asked")


@LATE
@pytest.mark.parametrize("mode", ["safe", "auto"])
async def test_a_search_of_the_whole_data_folder_is_closed(opened, mode):
    run = opened(mode)
    args = {"pattern": "x", "path": str(run.data)}
    assert await denial(run.system1, "Grep", args, str(run.wiki)) is not None


@pytest.mark.parametrize("who", ["system1", "agent"])
async def test_the_shell_is_told_the_same_closed_files(opened, who):
    run = opened("auto")
    rules = json.loads(Path(getattr(run, who).settings).read_text())["permissions"]["deny"]
    assert f"Read(//{str(run.data / 'jarvis.db').lstrip('/')})" in rules
    assert f"Read(//{str(Path.home() / '.ssh').lstrip('/')}/**)" in rules
    assert "Bash(osascript:*)" in rules


@LATE
async def test_a_file_created_in_the_data_folder_later_stays_closed(opened):
    run = opened("auto")
    later = run.data / "later.txt"
    later.write_text("kept")
    assert not await allowed(run.system1, "Read", str(later))
