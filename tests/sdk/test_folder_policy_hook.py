"""What the folder-policy hook asks `Access` about a file tool's call."""

from pathlib import Path

import pytest

from jarvis.sdk.folder_policy_hook import FolderPolicyHook
from jarvis.tools import Access


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A readable folder with a writable folder `out` inside."""
    root = tmp_path / "root"
    (root / "out").mkdir(parents=True)
    return root


async def decide(root: Path, tool_name: str, cwd: Path, **tool_input) -> str | None:
    hook = FolderPolicyHook(Access([root], [root / "out"], []))
    call = {"tool_name": tool_name, "tool_input": tool_input, "cwd": str(cwd)}
    output = await hook(call, "t-1", None)
    return output.get("hookSpecificOutput", {}).get("permissionDecision")


@pytest.mark.parametrize(
    ("tool_name", "key"),
    [("Write", "file_path"), ("Edit", "file_path"), ("NotebookEdit", "notebook_path")],
)
async def test_a_write_is_held_to_the_write_folders(root: Path, tool_name: str, key: str):
    assert await decide(root, tool_name, root, **{key: str(root / "out" / "a.md")}) is None
    assert await decide(root, tool_name, root, **{key: str(root / "a.md")}) == "deny"


async def test_a_call_without_a_path_is_judged_at_its_folder(root: Path):
    assert await decide(root, "Grep", root, pattern="x") is None
    assert await decide(root, "Grep", root.parent, pattern="x") == "deny"


@pytest.mark.parametrize("outside", ["file_path", "path"])
async def test_each_path_key_of_a_call_is_judged(root: Path, outside: str):
    keys = {"file_path": "out", "path": "out"} | {outside: str(root.parent)}
    assert await decide(root, "Grep", root, pattern="x", **keys) == "deny"
