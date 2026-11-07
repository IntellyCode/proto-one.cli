import os
import unicodedata
from itertools import takewhile
from pathlib import Path
from typing import Any

from loguru import logger

GLOB_CHARS = frozenset("*?[{")
JS_WHITESPACE = (
    "\t\n\v\f\r \xa0            "
    "    　﻿"
)


class WikiConfinementHook:
    """`PreToolUse` hook for `Read`, `Glob` and `Grep` that confines reads to a set of roots.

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
    matches of brace and class syntax that spells `..`, such as `{..,sub}/*` or
    `[.][.]/outside/*`.

    A call passes through with an empty decision when every target lies inside a root both as
    normalised and after `os.path.realpath`; every other call is denied. Each root counts under
    its normalised spelling and its real path.
    """

    def __init__(self, roots: list[Path]):
        self._roots = {
            Path(spelling)
            for root in roots
            for spelling in (os.path.normpath(os.path.abspath(root)), os.path.realpath(root))
        }

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns a deny decision for a target outside the roots and `{}` otherwise."""
        tool_name = input_data["tool_name"]
        tool_input = input_data["tool_input"]
        cwd = input_data["cwd"]
        paths = [tool_input[key] for key in ("file_path", "path") if key in tool_input]
        targets = [self._normalise(path, cwd) for path in paths or [""]]
        if tool_name == "Glob":
            pattern = tool_input["pattern"]
            segments = pattern.split("/")
            if ".." in segments or segments[0] == "~":
                return self._deny(tool_name, pattern)
            walk_root = self._normalise(tool_input.get("path", ""), cwd)
            targets.append(self._search_dir(pattern, walk_root, cwd))
        for target in targets:
            if not (self._inside(target) and self._inside(os.path.realpath(target))):
                return self._deny(tool_name, target)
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

    def _inside(self, path: str) -> bool:
        return any(Path(path).is_relative_to(root) for root in self._roots)

    def _deny(self, tool_name: str, target: str) -> dict:
        logger.info("Denied {} on {}: outside the confinement roots", tool_name, target)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"{target} is outside the readable roots",
            }
        }
