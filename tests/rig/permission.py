"""What the CLI does with a tool call, read from the client options a session opens with."""

import re
from typing import Any

from mcp.types import CallToolRequestParams, ListToolsRequest

PREFIX = "mcp__jarvis__"


def served(options: Any) -> list[str]:
    """The names of the `jarvis` tools the session serves."""
    return list(described(options))


def described(options: Any) -> dict[str, str]:
    """The description of each `jarvis` tool the session serves, by name."""
    server = options.mcp_servers.get("jarvis")
    if server is None:
        return {}
    coroutine = server["instance"]._request_handlers["tools/list"].handler(None, ListToolsRequest())
    try:
        coroutine.send(None)
    except StopIteration as done:
        return {tool.name: tool.description for tool in done.value.tools}
    coroutine.close()
    raise RuntimeError("tools/list suspended")


def held(options: Any, name: str) -> bool:
    """Whether the session holds the tool `name`."""
    if name.startswith(PREFIX):
        return name.removeprefix(PREFIX) in served(options)
    return isinstance(options.tools, dict) or name in options.tools


def closed_by_fence(options: Any, name: str) -> bool:
    """Whether a `PreToolUse` hook denies `name` whatever its input."""
    for matcher in (options.hooks or {}).get("PreToolUse", []):
        for hook in matcher.hooks:
            if type(hook).__name__ == "ToolFence" and re.fullmatch(matcher.matcher, name):
                return True
    return False


def standing(options: Any, name: str) -> str:
    """Returns `approved`, `judged` or `closed` for the tool `name`."""
    if not held(options, name) or name in options.disallowed_tools:
        return "closed"
    if closed_by_fence(options, name):
        return "closed"
    server = name.rsplit("__", 1)[0]
    if name in options.allowed_tools or server in options.allowed_tools:
        return "approved"
    return "judged" if options.permission_mode == "auto" else "closed"


async def denial(
    options: Any, name: str, args: dict, cwd: str | None = None, call: str = "toolu_check"
) -> str | None:
    """Runs the session's `PreToolUse` hooks and returns the reason of a denial."""
    reason = None
    data = {
        "tool_name": name,
        "tool_input": args,
        "hook_event_name": "PreToolUse",
        "cwd": cwd or str(options.cwd),
    }
    for matcher in (options.hooks or {}).get("PreToolUse", []):
        if matcher.matcher and not re.fullmatch(matcher.matcher, name):
            continue
        for hook in matcher.hooks:
            answer = await hook(data, call, None)
            output = answer.get("hookSpecificOutput") or {}
            if output.get("permissionDecision") == "deny":
                reason = output.get("permissionDecisionReason")
    return reason


async def invoke(options: Any, name: str, args: dict) -> tuple[str, bool]:
    """Calls the served `jarvis` tool `name`; returns its text and whether it failed."""
    handler = options.mcp_servers["jarvis"]["instance"]._request_handlers["tools/call"].handler
    result = await handler(None, CallToolRequestParams(name=name, arguments=args))
    result = getattr(result, "root", result)
    text = "\n".join(part.text for part in result.content if part.type == "text")
    failed = getattr(result, "isError", None) or getattr(result, "is_error", None)
    return text, bool(failed)
