"""Which paths are read and written, as a table of the ways a path can escape."""

import os
import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from jarvis.tools import Access
from jarvis.tools.access import _matches

CLOSED = ["~/.ssh/**", "**/.env", "**/.env.*", "C:/Users/a/.ssh/**"]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A root with a data folder inside, a sibling outside and links out of and into them."""
    root = tmp_path.resolve() / "home"
    data = root / "data"
    for folder in (data / "workspace", data / "memory", root / "notes"):
        folder.mkdir(parents=True)
    (tmp_path / "outside").mkdir()
    (root / "link_out").symlink_to(tmp_path / "outside")
    (root / "link_data").symlink_to(data)
    (data / "workspace" / "link_memory").symlink_to(data / "memory")
    return root


def rules(home: Path, write: bool = True) -> Access:
    roots = [home, home / "data" / "workspace"]
    return Access(
        roots,
        roots if write else [],
        CLOSED,
        home / "data",
        home / "data" / "workspace",
        cwd=home / "data" / "run",
    )


OPEN = ["{home}/notes.md", "{home}/data/workspace/draft.md", "  {home}/notes/a.md  "]
SHUT = [
    "{home}/data",
    "{home}/data/jarvis.db",
    "{home}/data/memory/MEMORY.md",
    "{home}/data/created/later.txt",
    "{home}/data/workspace/../jarvis.db",
    "{home}/data/workspace/link_memory/MEMORY.md",
    "{home}/link_data/jarvis.db",
    "{home}/link_out/note.md",
    "{home}/../outside/note.md",
    "/etc/passwd",
    "~/notes.txt",
    "~/.ssh/id_rsa",
    "{home}/.env",
    "{home}/.ENV",
    "{home}/DATA/jarvis.db",
    "~/.SSH/id_rsa",
    "{home}/notes/.env.local",
    "C:\\Users\\a\\.ssh\\id",
    "relative.txt",
]


@pytest.mark.parametrize("target", OPEN)
def test_an_open_path_is_read_and_written(home: Path, target: str):
    path = target.format(home=home)
    assert rules(home).read_reason(path) is None
    assert rules(home).write_reason(path) is None


@pytest.mark.parametrize("target", SHUT)
def test_a_closed_path_is_neither_read_nor_written(home: Path, target: str):
    path = target.format(home=home)
    assert rules(home).read_reason(path) is not None
    assert rules(home).write_reason(path) is not None


def test_without_write_folders_every_write_is_refused(home: Path):
    reason = rules(home, write=False).write_reason(str(home / "notes.md"))
    assert reason == f"{home}/notes.md is outside the folders this session may write"


def test_a_decomposed_name_is_judged_composed(home: Path):
    (home / "data" / unicodedata.normalize("NFD", "café")).mkdir()
    for form in ("NFC", "NFD"):
        path = str(home / "data" / unicodedata.normalize(form, "café") / "x")
        assert "closed" in rules(home).read_reason(path)


def test_the_data_folder_is_judged_at_each_call(home: Path):
    access = rules(home)
    later = home / "data" / "later.txt"
    later.write_text("kept")
    assert "closed" in access.read_reason(str(later))


@pytest.mark.parametrize(
    "pattern, folder",
    [
        ("../**", ""),
        ("~/**", ""),
        ("{home}/../outside/*", ""),
        ("/*", ""),
        ("*", "{home}/data"),
        ("memory/*", "{home}/data"),
        ("data/*", ""),
        ("{home}/link_out/*", ""),
        ("**/../../*.txt", ""),
        ("notes/../../outside/*", ""),
        ("/{{a,b}}/**", ""),
        ("{home}/../{{home,outside}}", ""),
        ("{home}/.. /*", ""),
    ],
)
def test_a_glob_that_searches_a_closed_folder_is_refused(home: Path, pattern, folder):
    reason = rules(home).glob_reason(pattern.format(home=home), folder.format(home=home), str(home))
    assert reason is not None


@pytest.mark.parametrize(
    "pattern",
    [
        "*.md",
        "**/*.md",
        "notes/*",
        "data/workspace/*",
        "{home}/notes/{{a,b}}/*",
        "{home}/not*/a.md",
        "{{..,sub}}/*",
        "{{..}}/outside/*",
        "[.][.]/outside/*",
    ],
)
def test_a_glob_over_an_open_folder_passes(home: Path, pattern):
    assert rules(home).glob_reason(pattern.format(home=home), "", str(home)) is None


@pytest.mark.parametrize(
    "padded",
    [" {out}", "{out}\t", "\n {out}\r\n", "\xa0{out}\ufeff", "\u3000~/"],
)
def test_a_padded_path_outside_is_refused(home: Path, padded: str):
    path = padded.format(out=home.parent / "outside")
    assert rules(home).read_reason(path, str(home)) is not None


@pytest.mark.parametrize("padded", [" notes", "\t{home}/ "])
def test_a_padded_path_inside_is_read(home: Path, padded: str):
    assert rules(home).read_reason(padded.format(home=home), str(home)) is None


def test_dot_dot_is_resolved_as_written_past_a_link(tmp_path: Path):
    root = tmp_path.resolve() / "root"
    (root / "a" / "b" / "c").mkdir(parents=True)
    (root / "deep").symlink_to(root / "a" / "b" / "c")
    access = Access([root], [root], [])
    assert os.path.realpath(root / "deep/../../..") == str(root)
    assert access.read_reason("deep/../../../secret.txt", str(root)) is not None
    assert access.glob_reason("*", "deep/../../..", str(root)) is not None
    assert access.read_reason("deep/..", str(root)) is None
    assert access.glob_reason("deep/*", "", str(root)) is None


def test_the_cli_rules_close_each_data_entry_but_the_workspace(home: Path):
    access = rules(home)
    (home / "data" / "jarvis.db").write_text("")
    denied = access.cli_rules()
    data = str(home / "data").lstrip("/")
    for tool in ("Read", "Edit"):
        assert f"{tool}(//{data}/jarvis.db)" in denied
        assert f"{tool}(//{data}/memory/**)" in denied
        assert f"{tool}({Path.home()}/.ssh/**)".replace("(/", "(//", 1) in denied
        assert f"{tool}(**/.env)" in denied
    assert not any("/data/workspace" in rule for rule in denied)
    assert f"Read(//{data})" not in denied
    assert denied[-2:] == ["Bash(osascript:*)", "Bash(shortcuts:*)"]


def test_without_a_data_folder_only_the_patterns_close(tmp_path: Path):
    access = Access([tmp_path], [], ["**/.env"])
    assert access.read_reason(str(tmp_path / "data" / "x")) is None
    assert len(access.cli_rules()) == 4


def test_a_refusal_names_the_path_judged_and_why(tmp_path: Path):
    root = tmp_path.resolve() / "root"
    (root / "secret").mkdir(parents=True)
    access = Access([root], [root], [f"{root}/secret/**"])
    closed, outside = f"{root}/secret/key", f"{tmp_path.resolve()}/note"
    assert (
        access.read_reason(closed) == f"{closed} lies in a folder or file closed to every session"
    )
    assert access.read_reason(outside) == f"{outside} is outside the readable folders"


def test_the_cli_rules_name_a_linked_data_folder_by_both_spellings(tmp_path: Path):
    real = tmp_path.resolve() / "real_data"
    (real / "memory").mkdir(parents=True)
    data = tmp_path.resolve() / "data"
    data.symlink_to(real)
    access = Access([tmp_path], [], [], data)
    (real / "echo_dumps").mkdir()
    rules = access.cli_rules()
    for folder in (data, real):
        for name in ("memory", "echo_dumps"):
            assert f"Read(//{str(folder).lstrip('/')}/{name}/**)" in rules


@pytest.mark.parametrize(
    ("spelling", "pattern", "matched"),
    [
        (str(PureWindowsPath(r"C:\Users\a\.ssh\id")), "C:/Users/a/.ssh/**", True),
        (str(PureWindowsPath(r"C:\Users\a\.ssh\id")), r"C:\Users\a/.ssh/**", True),
        (str(PureWindowsPath(r"C:\Users\a\proj\.env")), "**/.env", True),
        (str(PureWindowsPath(r"C:\Users\a\proj\notes.md")), "**/.env", False),
        (str(PureWindowsPath(r"C:\Users\a\other\id")), "C:/Users/a/.ssh/**", False),
        (str(PurePosixPath("/Users/a/.ssh/id")), "/Users/a/.ssh/**", True),
        (str(PurePosixPath("/Users/a/proj/.env")), "**/.env", True),
        (str(PurePosixPath("/Users/a/proj/notes.md")), "**/.env", False),
        (str(PurePosixPath("/Users/a/.ssh/id")), "C:/Users/a/.ssh/**", False),
    ],
)
def test_deny_patterns_match_posix_and_windows_spellings(spelling, pattern, matched):
    assert _matches(spelling, pattern) is matched
