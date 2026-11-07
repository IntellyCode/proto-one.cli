import os
import subprocess

import pytest

from jarvis.sdk.wiki_confinement_hook import WikiConfinementHook


@pytest.fixture
def wiki(tmp_path):
    root = tmp_path / "wiki"
    (root / "AmbiguityWiki").mkdir(parents=True)
    (root / "AmbiguityWiki" / "page.md").write_text("ambiguity")
    (tmp_path / "secret.txt").write_text("secret")
    os.symlink(tmp_path / "secret.txt", root / "link.md")
    return root


async def decide(hook: WikiConfinementHook, tool_name: str, cwd, **tool_input) -> str | None:
    input_data = {
        "hook_event_name": "PreToolUse",
        "session_id": "s-1",
        "cwd": str(cwd),
        "tool_name": tool_name,
        "tool_input": tool_input,
    }
    output = await hook(input_data, "t-1", None)
    return output.get("hookSpecificOutput", {}).get("permissionDecision")


async def test_allows_paths_inside_a_root(wiki):
    hook = WikiConfinementHook([wiki])
    page = wiki / "AmbiguityWiki" / "page.md"
    assert await decide(hook, "Read", wiki, file_path=str(page)) is None
    assert await decide(hook, "Read", wiki, file_path="AmbiguityWiki/page.md") is None
    assert await decide(hook, "Grep", wiki, pattern="aversion", path="AmbiguityWiki") is None
    assert await decide(hook, "Glob", wiki, pattern="AmbiguityWiki/**/*.md") is None


async def test_allows_path_less_calls_in_the_cwd(wiki):
    hook = WikiConfinementHook([wiki])
    assert await decide(hook, "Grep", wiki, pattern="aversion") is None
    assert await decide(hook, "Glob", wiki, pattern="**/*.md") is None


async def test_allows_every_root(wiki, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    hook = WikiConfinementHook([repo, wiki])
    assert await decide(hook, "Read", wiki, file_path=str(repo / "README.md")) is None
    assert await decide(hook, "Read", repo, file_path=str(wiki / "x.md")) is None


async def test_denies_dotdot_escapes(wiki):
    hook = WikiConfinementHook([wiki])
    nested = f"{wiki}/AmbiguityWiki/../../secret.txt"
    assert await decide(hook, "Read", wiki, file_path="../secret.txt") == "deny"
    assert await decide(hook, "Read", wiki, file_path=nested) == "deny"
    assert await decide(hook, "Grep", wiki, pattern="x", path="..") == "deny"
    assert await decide(hook, "Glob", wiki, pattern="../*.txt") == "deny"
    assert await decide(hook, "Glob", wiki, pattern="**/../../*.txt") == "deny"


async def test_denies_absolute_and_home_paths(wiki):
    hook = WikiConfinementHook([wiki])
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
    hook = WikiConfinementHook([wiki])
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
    hook = WikiConfinementHook([wiki])
    assert await decide(hook, "Read", wiki, file_path=str(wiki / "link.md")) == "deny"


async def test_denies_path_less_calls_outside_the_roots(wiki, tmp_path):
    hook = WikiConfinementHook([wiki])
    assert await decide(hook, "Grep", tmp_path, pattern="secret") == "deny"


PADDED_PATHS = [
    " {OUTSIDE}",
    "{OUTSIDE} ",
    "\t{OUTSIDE}",
    "{OUTSIDE}\t",
    "\n {OUTSIDE}\r\n",
    " {OUTSIDE}﻿",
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
    hook = WikiConfinementHook([wiki])
    path = padded.replace("{OUTSIDE}", str(wiki.parent))
    assert await decide(hook, tool_name, wiki, **{key: path}, **extra) == "deny"


@pytest.mark.parametrize("padded", [" AmbiguityWiki", "AmbiguityWiki\t", "\t{WIKI}/ ", " . "])
@pytest.mark.parametrize(("tool_name", "key", "extra"), PADDED_CALLS)
async def test_allows_whitespace_padded_paths_inside(wiki, padded, tool_name, key, extra):
    hook = WikiConfinementHook([wiki])
    path = padded.replace("{WIKI}", str(wiki))
    assert await decide(hook, tool_name, wiki, **{key: path}, **extra) is None


async def test_denies_whitespace_padded_glob_search_directory(wiki):
    hook = WikiConfinementHook([wiki])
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
    hook = WikiConfinementHook([deep])
    assert os.path.realpath(deep / "deep/../../..") == os.path.realpath(deep)
    assert await decide(hook, tool_name, deep, **tool_input) == "deny"


async def test_allows_symlinks_inside_the_root(deep):
    hook = WikiConfinementHook([deep])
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
    hook = WikiConfinementHook([wiki])
    outside = str(wiki.parent)
    tool_input = {key: value.replace("{OUTSIDE}", outside) for key, value in tool_input.items()}
    assert await decide(hook, tool_name, wiki, **tool_input) == "deny"


async def test_allows_grep_file_path_inside(wiki):
    hook = WikiConfinementHook([wiki])
    assert await decide(hook, "Grep", wiki, pattern="x", file_path="AmbiguityWiki") is None
