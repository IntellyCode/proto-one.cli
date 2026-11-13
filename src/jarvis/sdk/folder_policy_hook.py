import os
import unicodedata
from itertools import takewhile
from pathlib import Path, PurePosixPath
from typing import Any

from loguru import logger

GLOB_CHARS = frozenset("*?[{")
JS_WHITESPACE = (
    "\t\n\v\f\r \xa0            "
    "    　﻿"
)
WRITE_TOOLS = frozenset({"Write", "Edit", "NotebookEdit"})


class FolderPolicyHook:
    """`PreToolUse` hook for the file tools that bounds reads, writes and credential paths.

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
    entries match at any depth.

    A `Grep` call whose search directory can hold a deny pattern runs with those patterns
    excluded: the hook allows it with `updatedInput`, setting `glob` to one exclusion part per
    deny pattern under the search directory, and appending that exclusion after the model's
    `glob` when the call carries one. A `**/` pattern enters as it stands, a pattern with a
    fixed directory prefix enters as its path relative to the search directory, and a pattern
    outside the search directory is left out.

    A `Glob` or `Grep` whose search directory lies inside the fixed directory of a `/**` deny
    pattern is denied as a protected credential path; the fixed directory is the pattern's part
    before its first `*`, trimmed of a trailing `/`. A call passes through with an empty
    decision when every target lies inside a root both as normalised and after
    `os.path.realpath`; every other call is denied. Each root counts under its normalised
    spelling and its real path.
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
            search_dir = self._search_dir(pattern, walk_root, cwd)
            targets.append(search_dir)
        elif tool_name == "Grep":
            search_dir = self._normalise(tool_input.get("path", ""), cwd)
        else:
            search_dir = None
        if search_dir is not None and self._protected_dir(search_dir):
            return self._deny_call(tool_name, search_dir, "is a protected credential path")
        for target in targets:
            if self._credential(target):
                return self._deny_call(tool_name, target, "is a protected credential path")
        writing = tool_name in WRITE_TOOLS
        roots = self._write_roots if writing else self._read_roots
        reason = (
            "is outside the folders this task may write"
            if writing
            else "is outside the readable folders"
        )
        for target in targets:
            if not self._inside(target, roots):
                return self._deny_call(tool_name, target, reason)
        if tool_name == "Grep":
            return self._grep(tool_input, cwd)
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
            PurePosixPath(spelling).full_match(pattern)
            for spelling in (target, os.path.realpath(target))
            for pattern in self._deny
        )

    def _grep(self, tool_input: dict, cwd: str) -> dict:
        search_dir = self._normalise(tool_input.get("path", ""), cwd)
        parts = self._exclusion_parts(search_dir)
        if not parts:
            return {}
        exclusion = "!" + parts[0] if len(parts) == 1 else "!{" + ",".join(parts) + "}"
        logger.debug("Grep in {} excludes {}", search_dir, exclusion)
        glob = tool_input.get("glob")
        updated = exclusion if glob is None else f"{glob} {exclusion}"
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": {**tool_input, "glob": updated},
            }
        }

    def _protected_dir(self, search_dir: str) -> bool:
        for pattern in self._deny:
            fixed = self._fixed_dir(pattern)
            if fixed and Path(search_dir).is_relative_to(fixed):
                return True
        return False

    @staticmethod
    def _fixed_dir(pattern: str) -> str:
        if pattern.endswith("/**"):
            return pattern.split("*", 1)[0].rstrip("/")
        return ""

    def _exclusion_parts(self, search_dir: str) -> list[str]:
        parts = []
        for pattern in self._deny:
            if pattern.startswith("**/"):
                parts.append(pattern)
                continue
            fixed = pattern.split("*", 1)[0]
            if fixed and Path(fixed).is_relative_to(search_dir):
                parts.append(os.path.relpath(pattern, search_dir))
        return parts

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
        logger.info("Denied {} on {}: {}", tool_name, target, reason)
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
