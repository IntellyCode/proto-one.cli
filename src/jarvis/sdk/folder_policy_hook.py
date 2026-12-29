from typing import Any

from loguru import logger

from jarvis.tools import Access

WRITE_TOOLS = frozenset({"Write", "Edit", "NotebookEdit"})


class FolderPolicyHook:
    """`PreToolUse` hook that asks `Access` about each target of a file tool.

    Each of `tool_input["file_path"]` and `tool_input["path"]` (`notebook_path` for a write tool)
    that is present is a target; a call with neither targets the session `cwd`. `Write`, `Edit`
    and `NotebookEdit` ask whether a target is writable, every other tool whether it is readable,
    and a `Glob` pattern's search directory is asked about too. A call passes with `{}` when every
    target passes, and is denied with the reason of the first that fails.
    """

    def __init__(self, access: Access):
        self._access = access

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        """Returns a deny decision for a refused target, and `{}` for a passing call."""
        tool_name = input_data["tool_name"]
        tool_input = input_data["tool_input"]
        cwd = input_data["cwd"]
        writing = tool_name in WRITE_TOOLS
        keys = ("file_path", "notebook_path") if writing else ("file_path", "path")
        paths = [tool_input[key] for key in keys if key in tool_input]
        judge = self._access.write_reason if writing else self._access.read_reason
        reasons = [judge(path, cwd) for path in paths or [""]]
        if tool_name == "Glob":
            reasons.append(
                self._access.glob_reason(tool_input["pattern"], tool_input.get("path", ""), cwd)
            )
        reason = next(filter(None, reasons), None)
        if reason is None:
            logger.debug("Allowed: tool={} paths={!r}", tool_name, paths)
            return {}
        logger.debug("Denied: tool={} reason={!r}", tool_name, reason)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
