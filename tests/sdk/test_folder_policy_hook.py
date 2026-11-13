import os
import subprocess
from pathlib import Path

import pytest

from jarvis.sdk.folder_policy_hook import FolderPolicyHook


@pytest.fixture
def wiki(tmp_path):
    root = tmp_path / "wiki"
    (root / "AmbiguityWiki").mkdir(parents=True)
    (root / "AmbiguityWiki" / "page.md").write_text("ambiguity")
    (tmp_path / "secret.txt").write_text("secret")
    os.symlink(tmp_path / "secret.txt", root / "link.md")
    return root


def hook_for(root, deny=()):
    return FolderPolicyHook([root], [], list(deny))


async def call(hook: FolderPolicyHook, tool_name: str, cwd, **tool_input) -> dict:
    input_data = {
        "hook_event_name": "PreToolUse",
        "session_id": "s-1",
        "cwd": str(cwd),
        "tool_name": tool_name,
        "tool_input": tool_input,
    }
    return await hook(input_data, "t-1", None)


async def decide(hook: FolderPolicyHook, tool_name: str, cwd, **tool_input) -> str | None:
    output = await call(hook, tool_name, cwd, **tool_input)
    return output.get("hookSpecificOutput", {}).get("permissionDecision")


async def reason(hook: FolderPolicyHook, tool_name: str, cwd, **tool_input) -> str | None:
    output = await call(hook, tool_name, cwd, **tool_input)
    return output.get("hookSpecificOutput", {}).get("permissionDecisionReason")


async def test_allows_paths_inside_a_root(wiki):
    hook = hook_for(wiki)
    page = wiki / "AmbiguityWiki" / "page.md"
    assert await decide(hook, "Read", wiki, file_path=str(page)) is None
    assert await decide(hook, "Read", wiki, file_path="AmbiguityWiki/page.md") is None
    assert await decide(hook, "Grep", wiki, pattern="aversion", path="AmbiguityWiki") is None
    assert await decide(hook, "Glob", wiki, pattern="AmbiguityWiki/**/*.md") is None


async def test_allows_path_less_calls_in_the_cwd(wiki):
    hook = hook_for(wiki)
    assert await decide(hook, "Grep", wiki, pattern="aversion") is None
    assert await decide(hook, "Glob", wiki, pattern="**/*.md") is None


async def test_allows_every_root(wiki, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    hook = FolderPolicyHook([repo, wiki], [], [])
    assert await decide(hook, "Read", wiki, file_path=str(repo / "README.md")) is None
    assert await decide(hook, "Read", repo, file_path=str(wiki / "x.md")) is None


async def test_denies_dotdot_escapes(wiki):
    hook = hook_for(wiki)
    nested = f"{wiki}/AmbiguityWiki/../../secret.txt"
    assert await decide(hook, "Read", wiki, file_path="../secret.txt") == "deny"
    assert await decide(hook, "Read", wiki, file_path=nested) == "deny"
    assert await decide(hook, "Grep", wiki, pattern="x", path="..") == "deny"
    assert await decide(hook, "Glob", wiki, pattern="../*.txt") == "deny"
    assert await decide(hook, "Glob", wiki, pattern="**/../../*.txt") == "deny"


async def test_denies_absolute_and_home_paths(wiki):
    hook = hook_for(wiki)
    assert await decide(hook, "Read", wiki, file_path="/etc/hosts") == "deny"
    assert await decide(hook, "Read", wiki, file_path="~/notes.txt") == "deny"
    assert await decide(hook, "Glob", wiki, pattern="/etc/*") == "deny"
    assert await decide(hook, "Glob", wiki, pattern="~/**/*") == "deny"


GLOB_DECISIONS = [
    ("*.md", None),
    ("**/*.md", None),
    ("AmbiguityWiki/**/*.md", None),
    ("{WIKI}/AmbiguityWiki/*.md", None),
    ("{WIKI}/**/*.md", None),
    ("{WIKI}/Amb*/page.md", None),
    ("{..,sub}/*", None),
    ("{..}/outside/*", None),
    ("[.][.]/outside/*", None),
    ("/U*/alex/.ssh/*", "deny"),
    ("/**/id_rsa*", "deny"),
    ("/*", "deny"),
    ("/{a,b}/**", "deny"),
    ("/{private,opt}/zz*", "deny"),
    ("{WIKI_PARENT}/*/x", "deny"),
    ("{WIKI_PARENT}/{wiki,secret.txt}", "deny"),
]


@pytest.mark.parametrize(("pattern", "decision"), GLOB_DECISIONS)
async def test_confines_every_glob_to_its_search_directory(wiki, pattern, decision):
    hook = hook_for(wiki)
    pattern = pattern.replace("{WIKI}", str(wiki)).replace("{WIKI_PARENT}", str(wiki.parent))
    assert await decide(hook, "Glob", wiki, pattern=pattern) == decision


async def test_dotdot_spelled_by_braces_and_classes_matches_inside_the_walk_root(tmp_path):
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "in.txt").write_text("in")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "out.txt").write_text("out")
    listed = {}
    for pattern in ["{..,sub}/*", "{..}/outside/*", "[.][.]/outside/*"]:
        result = subprocess.run(
            ["rg", "--files", "--glob", pattern, "--no-ignore", "--hidden"],
            cwd=root,
            capture_output=True,
            text=True,
        )
        listed[pattern] = result.stdout.split()
    assert listed == {"{..,sub}/*": ["sub/in.txt"], "{..}/outside/*": [], "[.][.]/outside/*": []}


async def test_denies_symlinks_pointing_outside(wiki):
    hook = hook_for(wiki)
    assert await decide(hook, "Read", wiki, file_path=str(wiki / "link.md")) == "deny"


async def test_denies_path_less_calls_outside_the_roots(wiki, tmp_path):
    hook = hook_for(wiki)
    assert await decide(hook, "Grep", tmp_path, pattern="secret") == "deny"


PADDED_PATHS = [
    " {OUTSIDE}",
    "{OUTSIDE} ",
    "\t{OUTSIDE}",
    "{OUTSIDE}\t",
    "\n {OUTSIDE}\r\n",
    " {OUTSIDE}﻿",
    "\t~/",
    " ~",
    "~ ",
    " ~/notes.txt\t",
    "　~/",
]
PADDED_CALLS = [
    ("Read", "file_path", {}),
    ("Grep", "path", {"pattern": "x"}),
    ("Glob", "path", {"pattern": "*"}),
]


@pytest.mark.parametrize("padded", PADDED_PATHS)
@pytest.mark.parametrize(("tool_name", "key", "extra"), PADDED_CALLS)
async def test_denies_whitespace_padded_paths_outside(wiki, padded, tool_name, key, extra):
    hook = hook_for(wiki)
    path = padded.replace("{OUTSIDE}", str(wiki.parent))
    assert await decide(hook, tool_name, wiki, **{key: path}, **extra) == "deny"


@pytest.mark.parametrize("padded", [" AmbiguityWiki", "AmbiguityWiki\t", "\t{WIKI}/ ", " . "])
@pytest.mark.parametrize(("tool_name", "key", "extra"), PADDED_CALLS)
async def test_allows_whitespace_padded_paths_inside(wiki, padded, tool_name, key, extra):
    hook = hook_for(wiki)
    path = padded.replace("{WIKI}", str(wiki))
    assert await decide(hook, tool_name, wiki, **{key: path}, **extra) is None


async def test_denies_whitespace_padded_glob_search_directory(wiki):
    hook = hook_for(wiki)
    assert await decide(hook, "Glob", wiki, pattern=f"{wiki.parent} /*") == "deny"
    assert await decide(hook, "Glob", wiki, pattern=f"{wiki}/Amb*/page.md") is None


@pytest.fixture
def deep(tmp_path):
    root = tmp_path / "root"
    (root / "a" / "b" / "c").mkdir(parents=True)
    os.symlink(root / "a" / "b" / "c", root / "deep")
    return root


DEEP_CALLS = [
    ("Read", {"file_path": "deep/../../../secret.txt"}),
    ("Grep", {"pattern": "x", "path": "deep/../../.."}),
    ("Glob", {"pattern": "*", "path": "deep/../../.."}),
]


@pytest.mark.parametrize(("tool_name", "tool_input"), DEEP_CALLS)
async def test_resolves_dotdot_lexically_past_symlinks(deep, tool_name, tool_input):
    hook = hook_for(deep)
    assert os.path.realpath(deep / "deep/../../..") == os.path.realpath(deep)
    assert await decide(hook, tool_name, deep, **tool_input) == "deny"


async def test_allows_symlinks_inside_the_root(deep):
    hook = hook_for(deep)
    assert await decide(hook, "Grep", deep, pattern="x", path="deep/..") is None
    assert await decide(hook, "Glob", deep, pattern="deep/*") is None


TWO_KEY_CALLS = [
    ("Read", {"file_path": "AmbiguityWiki/page.md", "path": "{OUTSIDE}"}),
    ("Read", {"file_path": "{OUTSIDE}", "path": "AmbiguityWiki"}),
    ("Grep", {"pattern": "x", "file_path": "AmbiguityWiki", "path": "{OUTSIDE}"}),
    ("Grep", {"pattern": "x", "file_path": "{OUTSIDE}", "path": "AmbiguityWiki"}),
    ("Glob", {"pattern": "*", "file_path": "AmbiguityWiki", "path": "{OUTSIDE}"}),
    ("Glob", {"pattern": "*", "file_path": "{OUTSIDE}", "path": "AmbiguityWiki"}),
]


@pytest.mark.parametrize(("tool_name", "tool_input"), TWO_KEY_CALLS)
async def test_denies_when_any_path_key_is_outside(wiki, tool_name, tool_input):
    hook = hook_for(wiki)
    outside = str(wiki.parent)
    tool_input = {key: value.replace("{OUTSIDE}", outside) for key, value in tool_input.items()}
    assert await decide(hook, tool_name, wiki, **tool_input) == "deny"


async def test_allows_grep_file_path_inside(wiki):
    hook = hook_for(wiki)
    assert await decide(hook, "Grep", wiki, pattern="x", file_path="AmbiguityWiki") is None


async def test_a_read_of_a_credential_stays_denied(tmp_path):
    (tmp_path / "a").mkdir()
    target = tmp_path / "a" / ".env"
    target.write_text("TOKEN=OSPREY")
    hook = hook_for(tmp_path, ["**/.env"])
    assert await decide(hook, "Read", tmp_path, file_path=str(target)) == "deny"
    assert await reason(hook, "Read", tmp_path, file_path=str(target)) == (
        f"{target} is a protected credential path"
    )


async def test_a_tilde_pattern_matches_the_home_directory(monkeypatch, tmp_path):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_rsa").write_text("key")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], ["~/.ssh/**"])
    assert await decide(hook, "Read", home, file_path=str(home / ".ssh" / "id_rsa")) == "deny"


async def test_a_write_inside_a_write_root_passes(tmp_path):
    root = tmp_path / "root"
    (root / "out").mkdir(parents=True)
    hook = FolderPolicyHook([root], [root / "out"], [])
    assert await decide(hook, "Write", root, file_path=str(root / "out" / "a.md")) is None
    assert await decide(hook, "Edit", root, file_path=str(root / "out" / "a.md")) is None
    notebook = root / "out" / "a.ipynb"
    assert await decide(hook, "NotebookEdit", root, notebook_path=str(notebook)) is None


async def test_a_write_outside_the_write_roots_is_denied(tmp_path):
    root = tmp_path / "root"
    (root / "out").mkdir(parents=True)
    hook = FolderPolicyHook([root], [root / "out"], [])
    target = root / "a.md"
    assert await decide(hook, "Edit", root, file_path=str(target)) == "deny"
    assert await reason(hook, "Edit", root, file_path=str(target)) == (
        f"{target} is outside the folders this task may write"
    )


async def test_a_write_to_a_credential_is_denied_even_in_a_write_root(tmp_path):
    hook = FolderPolicyHook([tmp_path], [tmp_path], ["**/.env"])
    assert await decide(hook, "Write", tmp_path, file_path=str(tmp_path / ".env")) == "deny"


async def test_a_symlink_into_a_credential_is_denied(tmp_path):
    (tmp_path / ".ssh").mkdir()
    key = tmp_path / ".ssh" / "key"
    key.write_text("key")
    os.symlink(key, tmp_path / "x")
    hook = hook_for(tmp_path, ["**/.ssh/**"])
    assert await decide(hook, "Read", tmp_path, file_path=str(tmp_path / "x")) == "deny"


async def test_a_pathless_glob_at_the_home_folder_passes(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], ["~/.ssh/**"])
    assert await call(hook, "Glob", home, pattern="**/*.pdf") == {}


async def test_a_grep_without_a_glob_excludes_the_credential_patterns(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], ["**/.env", "~/.ssh/**"])
    output = await call(hook, "Grep", home, pattern="OSPREY")
    assert output["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert output["hookSpecificOutput"]["updatedInput"]["glob"] == "!{**/.env,.ssh/**}"


CREDENTIAL_DENY = ["**/.env", "**/.env.*", "~/.ssh/**"]


async def test_a_brace_glob_runs_with_the_exclusion_after_it(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], CREDENTIAL_DENY)
    output = await call(hook, "Grep", home, pattern="x", glob="{.env,a.txt}")
    assert output["hookSpecificOutput"]["updatedInput"]["glob"] == (
        "{.env,a.txt} !{**/.env,**/.env.*,.ssh/**}"
    )


async def test_a_negated_glob_runs_with_the_exclusion_after_it(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], CREDENTIAL_DENY)
    output = await call(hook, "Grep", home, pattern="x", glob="!*.py")
    assert output["hookSpecificOutput"]["updatedInput"]["glob"] == (
        "!*.py !{**/.env,**/.env.*,.ssh/**}"
    )


async def test_a_recursive_glob_runs_with_the_exclusion_after_it(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], CREDENTIAL_DENY)
    output = await call(hook, "Grep", home, pattern="x", glob="**/.ssh/*")
    assert output["hookSpecificOutput"]["updatedInput"]["glob"] == (
        "**/.ssh/* !{**/.env,**/.env.*,.ssh/**}"
    )


async def test_a_narrow_glob_runs_with_the_exclusion_after_it(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], CREDENTIAL_DENY)
    output = await call(hook, "Grep", home, pattern="x", glob="*.py")
    assert output["hookSpecificOutput"]["updatedInput"]["glob"] == (
        "*.py !{**/.env,**/.env.*,.ssh/**}"
    )


async def test_a_type_filter_runs_with_the_exclusion(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], CREDENTIAL_DENY)
    output = await call(hook, "Grep", home, pattern="x", type="py")
    assert output["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert output["hookSpecificOutput"]["updatedInput"]["glob"] == (
        "!{**/.env,**/.env.*,.ssh/**}"
    )


async def test_a_grep_inside_a_protected_folder_is_denied(monkeypatch, tmp_path):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], CREDENTIAL_DENY)
    assert await decide(hook, "Grep", home, pattern="x", path=str(home / ".ssh")) == "deny"
    assert await reason(hook, "Grep", home, pattern="x", path=str(home / ".ssh")) == (
        f"{home / '.ssh'} is a protected credential path"
    )


async def test_a_glob_inside_a_protected_folder_is_denied(monkeypatch, tmp_path):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], CREDENTIAL_DENY)
    tool_input = {"pattern": "*", "path": str(home / ".ssh")}
    assert await decide(hook, "Glob", home, **tool_input) == "deny"
    assert await reason(hook, "Glob", home, **tool_input) == (
        f"{home / '.ssh'} is a protected credential path"
    )


async def test_a_grep_in_a_folder_far_from_fixed_patterns_excludes_only_the_anywhere_patterns(
    monkeypatch, tmp_path
):
    home = tmp_path / "home"
    projects = home / "Projects"
    projects.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    hook = FolderPolicyHook([home], [], ["**/.env", "~/.ssh/**"])
    output = await call(hook, "Grep", home, pattern="x", path=str(projects))
    assert output["hookSpecificOutput"]["updatedInput"]["glob"] == "!**/.env"
