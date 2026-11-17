"""The MCP text reply, the read-only annotation and the empty schema every tool set shares."""

from typing import Any

from claude_agent_sdk import ToolAnnotations

READ_ONLY = ToolAnnotations(readOnlyHint=True)
EMPTY_SCHEMA = {"type": "object", "properties": {}}


def text(text: str) -> dict[str, Any]:
    """Returns the MCP content list that carries `text`."""
    return {"content": [{"type": "text", "text": text}]}
