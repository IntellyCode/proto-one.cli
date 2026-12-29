import os
import unicodedata
from collections.abc import Sequence
from itertools import takewhile
from pathlib import Path, PurePosixPath, PureWindowsPath

GLOB_CHARS = frozenset("*?[{")
JS_WHITESPACE = "\t\n\v\f\r \xa0                　﻿"
CLOSED = "lies in a folder or file closed to every session"
UNREADABLE = "is outside the readable folders"
UNWRITABLE = "is outside the folders this session may write"
SHELL_RULES = ["Bash(osascript:*)", "Bash(shortcuts:*)"]


class Access:
    r"""Which paths a session reads and writes.

    A path is readable inside a read folder and writable inside a write folder, unless it matches
    a closed pattern or lies in the data folder outside its one open folder. That second rule is
    judged at each call, so it covers a file created after the sessions opened.

    A path is normalised as the bundled CLI (`claude_agent_sdk/_bundled/claude` 2.1.319)
    normalises it: the CLI resolves `Read` `file_path` with `I_` and `Grep` and `Glob` `path` with
    `mt`, and both call `P`, exported beside them at byte offset 260461029 of the binary. `P`
    trims JavaScript whitespace, maps `~` and a `~/` prefix onto the home directory, resolves the
    rest against the `cwd` with `path.resolve` or `path.normalize`, which handle `..` lexically,
    and applies Unicode NFC. Both the normalised path and its real path must pass.

    What is closed is closed in any letter case, since a Mac opens `Data` and `data` as one folder.
    A closed pattern takes `~` for the home folder and `**` for any depth, and matches with
    `PurePosixPath.full_match`. A spelling in Windows form matches in POSIX form too, so
    `C:\\Users\\a\\.ssh\\id` matches `C:/Users/a/.ssh/**`.
    """

    def __init__(
        self,
        read: Sequence[Path],
        write: Sequence[Path],
        closed: Sequence[str],
        data_dir: Path | None = None,
        open_folder: Path | None = None,
        cwd: Path | None = None,
    ):
        """Builds the rules of one run.

        Args:
            read: The folders read from.
            write: The folders written to; empty closes every write.
            closed: The path patterns closed to reads and writes.
            data_dir: The folder that is closed apart from `open_folder`; None closes none.
            open_folder: The one open folder inside `data_dir`.
            cwd: The folder a relative path resolves against, the home folder by default.
        """
        self.read = list(read)
        self.write = list(write)
        self._read_roots = _root_spellings(read)
        self._write_roots = _root_spellings(write)
        self._closed = list(closed)
        self._patterns = [_expand(pattern).casefold() for pattern in closed]
        self._data_dir = data_dir
        self._open_folder = open_folder
        self._data = _folder_spellings(data_dir)
        self._open = _folder_spellings(open_folder)
        self._cwd = str(cwd or Path.home())

    def read_reason(self, path: str, cwd: str | None = None) -> str | None:
        """Returns None when `path` is readable, else the path judged and why it is not."""
        return self._judge(_normalise(path, cwd or self._cwd), self._read_roots, UNREADABLE)

    def write_reason(self, path: str, cwd: str | None = None) -> str | None:
        """Returns None when `path` is writable, else the path judged and why it is not."""
        return self._judge(_normalise(path, cwd or self._cwd), self._write_roots, UNWRITABLE)

    def glob_reason(self, pattern: str, folder: str, cwd: str) -> str | None:
        """Returns None when the glob `pattern`, searched from `folder`, stays readable.

        A pattern with a `..` segment or a leading `~` segment is refused. For an absolute pattern
        the CLI (`getPath`, `eQo` and `s9e`, at byte offset 270855596) takes the pattern up to the
        last `/` before its first `*`, `?`, `[` or `{`, or `/` when that `/` is the first
        character, or the pattern's `dirname` when it holds only literal characters. For a
        relative pattern the search directory is the literal part up to its last `/`, joined to
        `folder`. The CLI (`irn`, `tQo`) passes the rest of the pattern to ripgrep as
        `--files --glob <rest>` with that directory as the walk root; `--glob` filters the paths
        found by the walk, so every match lies inside the search directory, brace and class
        syntax that spells `..` included.
        """
        segments = pattern.split("/")
        if ".." in segments or segments[0] == "~":
            return f"{pattern} {UNREADABLE}"
        prefix = "".join(takewhile(lambda char: char not in GLOB_CHARS, pattern))
        if not pattern.startswith("/"):
            walk_root = _normalise(folder, cwd)
            searched = os.path.normpath(os.path.join(walk_root, prefix[: prefix.rfind("/") + 1]))
        elif prefix == pattern:
            searched = os.path.dirname(pattern.rstrip("/") or "/")
        else:
            searched = prefix[: prefix.rfind("/")] or "/"
        return self.read_reason(searched, cwd)

    def cli_rules(self) -> list[str]:
        """Returns the `permissions.deny` rules of a CLI settings file, as the disk is now.

        A `Read` and an `Edit` rule for each closed pattern and, for the data folder, for each
        entry directly inside it other than the open folder (the CLI's deny rules win over allow
        rules, so the open folder is expressed by denying its siblings), then the shell commands
        that script the Mac.
        """
        patterns = list(self._closed)
        if self._data_dir is not None and self._data_dir.is_dir():
            spellings = dict.fromkeys([str(self._data_dir), os.path.realpath(self._data_dir)])
            kept = None if self._open_folder is None else self._open_folder.name
            patterns += [
                pattern
                for name in sorted(entry.name for entry in self._data_dir.iterdir())
                if name != kept
                for spelling in spellings
                for pattern in (f"{spelling}/{name}", f"{spelling}/{name}/**")
            ]
        rules = [
            f"{tool}({_rule(pattern)})"
            for pattern in dict.fromkeys(patterns)
            for tool in ("Read", "Edit")
        ]
        return rules + SHELL_RULES

    def _judge(self, target: str, roots: set[Path], outside: str) -> str | None:
        spellings = (target, os.path.realpath(target))
        if any(self._is_closed(spelling) for spelling in spellings):
            return f"{target} {CLOSED}"
        if not all(any(Path(s).is_relative_to(root) for root in roots) for s in spellings):
            return f"{target} {outside}"
        return None

    def _is_closed(self, target: str) -> bool:
        spelling = target.casefold()
        forms = (
            PurePosixPath(spelling),
            PurePosixPath(PureWindowsPath(spelling).as_posix()),
        )
        return any(_matches(spelling, pattern) for pattern in self._patterns) or any(
            _inside(form, self._data) and not _inside(form, self._open) for form in forms
        )


def _inside(path: PurePosixPath, folders: list[PurePosixPath]) -> bool:
    return any(path.is_relative_to(folder) for folder in folders)


def _folder_spellings(folder: Path | None) -> list[PurePosixPath]:
    if folder is None:
        return []
    return [
        PurePosixPath(PureWindowsPath(unicodedata.normalize("NFC", spelling)).as_posix().casefold())
        for spelling in (os.path.normpath(os.path.abspath(folder)), os.path.realpath(folder))
    ]


def _root_spellings(roots: Sequence[Path]) -> set[Path]:
    return {
        Path(spelling)
        for root in roots
        for spelling in (os.path.normpath(os.path.abspath(root)), os.path.realpath(root))
    }


def _normalise(path: str, cwd: str) -> str:
    trimmed = path.strip(JS_WHITESPACE)
    if trimmed == "~" or trimmed.startswith("~/"):
        trimmed = os.path.join(Path.home(), trimmed[2:])
    resolved = os.path.normpath(os.path.join(cwd, trimmed))
    if resolved.startswith("//"):
        resolved = resolved[1:]
    return unicodedata.normalize("NFC", resolved)


def _expand(pattern: str) -> str:
    if pattern == "~" or pattern.startswith("~/"):
        return str(Path.home()) + pattern[1:]
    return pattern


def _rule(pattern: str) -> str:
    pattern = _expand(pattern)
    if pattern.startswith("/"):
        return "//" + pattern[1:]
    return pattern


def _matches(spelling: str, pattern: str) -> bool:
    r"""Returns whether `spelling` matches the closed `pattern`, each read in POSIX form.

    A POSIX spelling matches as written. A Windows spelling, such as `C:\\Users\\a\\.ssh\\id`,
    matches as `C:/Users/a/.ssh/id`, and the pattern takes the same form.
    """
    if PurePosixPath(spelling).full_match(pattern):
        return True
    return PurePosixPath(PureWindowsPath(spelling).as_posix()).full_match(
        PureWindowsPath(pattern).as_posix()
    )
