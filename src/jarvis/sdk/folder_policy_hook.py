import os
import unicodedata
from itertools import takewhile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from loguru import logger

GLOB_CHARS = frozenset("*?[{")
JS_WHITESPACE = "\t\n\v\f\r \xa0                　﻿"
WRITE_TOOLS = frozenset({"Write", "Edit", "NotebookEdit"})


class FolderPolicyHook:
    r"""`PreToolUse` hook for the file tools that bounds reads, writes and credential paths.

    `Read`, `Glob` and `Grep` pass when every target lies inside a read root; `Write`, `Edit` and
    `NotebookEdit` pass when their `file_path` (or `notebook_path`) lies inside a write root. A
    target matching a deny pattern is denied for every tool. Targets are normalised as the bundled
    CLI normalises them, and both the normalised path and its real path must pass.

    Each of `tool_input["file_path"]` and `tool_input["path"]` that is present is a target; a call
    with neither targets the session `cwd`. A target is normalised as the bundled CLI
    (`claude_agent_sdk/_bundled/claude` 2.1.319) normalises it: the CLI resolves `Read`
    `file_path` with `I_` and `Grep` and `Glob` `path` with `mt`, and both call `P`, exported
    beside them at byte offset 260461029 of the binary. `P` trims JavaScript whitespace, maps `~`
    and a `~/` prefix onto the home directory, resolves the rest against the `cwd` with
    `path.resolve` or `path.normalize`, which handle `..` lexically, and applies Unicode NFC.

    A `Glob` pattern with a `..` segment or a leading `~` segment is denied. Every other `Glob`
    pattern adds its search directory as a target. For an absolute pattern the CLI (`getPath`,
    `eQo` and `s9e`, at byte offset 270855596) takes the pattern up to the last `/` before its
    first `*`, `?`, `[` or `{`, or `/` when that `/` is the first character, or the pattern's
    `dirname` when it holds only literal characters, and passes it through `mt`. For a relative
    pattern the search directory is the literal part up to its last `/`, joined to the
    normalised `path`. The CLI (`irn`, `tQo`) passes the rest of the pattern to ripgrep as
    `--files --glob <rest>` with the search directory as the walk root; `--glob` filters the
    paths found by that walk, so every match lies inside the search directory, including
    matches of brace and class syntax that spell `..`, such as `{..,sub}/*` or
    `[.][.]/outside/*`.

    `~` in a deny pattern expands to the home directory. A pattern matches with
    `PurePosixPath.full_match`, against both the normalised path and its real path, so `**/`
    entries match at any depth. A spelling in Windows form matches in POSIX form too: its
    backslashes become separators, so `C:\\Users\\a\\.ssh\\id` matches `C:/Users/a/.ssh/**`.

    The deny patterns apply to every target, the folder a `Glob` or `Grep` searches included. A
    call passes through with an empty decision when every target clears the deny patterns and
    lies inside a root both as normalised and after `os.path.realpath`; every other call is
    denied. Each root counts under its normalised spelling and its real path.
    """

    def __init__(self, read_roots: list[Path], write_roots: list[Path], deny: list[str]):
        self._read_roots = self._root_spellings(read_roots)
        self._write_roots = self._root_spellings(write_roots)
        self._deny = [_expand(pattern) for pattern in deny]

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns a deny decision for a target outside the policy, and `{}` for a passing call."""
        tool_name = input_data["tool_name"]
        tool_input = input_data["tool_input"]
        cwd = input_data["cwd"]
        keys = ("file_path", "notebook_path") if tool_name in WRITE_TOOLS else ("file_path", "path")
        paths = [tool_input[key] for key in keys if key in tool_input]
        targets = [self._normalise(path, cwd) for path in paths or [""]]
        if tool_name == "Glob":
            pattern = tool_input["pattern"]
            segments = pattern.split("/")
            if ".." in segments or segments[0] == "~":
                return self._deny_call(tool_name, pattern, "is outside the readable folders")
            walk_root = self._normalise(tool_input.get("path", ""), cwd)
            targets.append(self._search_dir(pattern, walk_root, cwd))
        for target in targets:
            if self._credential(target):
                return self._deny_call(
                    tool_name, target, "lies in a folder or file closed to every session"
                )
        writing = tool_name in WRITE_TOOLS
        roots = self._write_roots if writing else self._read_roots
        reason = (
            "is outside the folders this session may write"
            if writing
            else "is outside the readable folders"
        )
        for target in targets:
            if not self._inside(target, roots):
                return self._deny_call(tool_name, target, reason)
        logger.debug("Allowed: tool={} targets={!r}", tool_name, targets)
        return {}

    @staticmethod
    def _normalise(path: str, cwd: str) -> str:
        trimmed = path.strip(JS_WHITESPACE)
        if trimmed == "~" or trimmed.startswith("~/"):
            trimmed = os.path.join(Path.home(), trimmed[2:])
        resolved = os.path.normpath(os.path.join(cwd, trimmed))
        if resolved.startswith("//"):
            resolved = resolved[1:]
        return unicodedata.normalize("NFC", resolved)

    def _search_dir(self, pattern: str, walk_root: str, cwd: str) -> str:
        prefix = "".join(takewhile(lambda char: char not in GLOB_CHARS, pattern))
        if not pattern.startswith("/"):
            return os.path.normpath(os.path.join(walk_root, prefix[: prefix.rfind("/") + 1]))
        if prefix == pattern:
            return self._normalise(os.path.dirname(pattern.rstrip("/") or "/"), cwd)
        return self._normalise(prefix[: prefix.rfind("/")] or "/", cwd)

    def _credential(self, target: str) -> bool:
        return any(
            _matches(spelling, pattern)
            for spelling in (target, os.path.realpath(target))
            for pattern in self._deny
        )

    @staticmethod
    def _root_spellings(roots: list[Path]) -> set[Path]:
        return {
            Path(spelling)
            for root in roots
            for spelling in (os.path.normpath(os.path.abspath(root)), os.path.realpath(root))
        }

    @staticmethod
    def _inside(target: str, roots: set[Path]) -> bool:
        return all(
            any(Path(spelling).is_relative_to(root) for root in roots)
            for spelling in (target, os.path.realpath(target))
        )

    @staticmethod
    def _deny_call(tool_name: str, target: str, reason: str) -> dict:
        logger.debug("Denied: tool={} target={!r} reason={!r}", tool_name, target, reason)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"{target} {reason}",
            }
        }


def _expand(pattern: str) -> str:
    if pattern == "~" or pattern.startswith("~/"):
        return str(Path.home()) + pattern[1:]
    return pattern


def _matches(spelling: str, pattern: str) -> bool:
    r"""Returns whether `spelling` matches the deny `pattern`, each read in POSIX form.

    A POSIX spelling matches as written. A Windows spelling, such as `C:\\Users\\a\\.ssh\\id`,
    matches as `C:/Users/a/.ssh/id`, and the pattern takes the same form.
    """
    if PurePosixPath(spelling).full_match(pattern):
        return True
    return PurePosixPath(PureWindowsPath(spelling).as_posix()).full_match(
        PureWindowsPath(pattern).as_posix()
    )
