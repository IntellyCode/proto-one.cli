"""The MCP text reply and the empty schema every tool set shares."""

from typing import Any

EMPTY_SCHEMA = {"type": "object", "properties": {}}


def text(text: str) -> dict[str, Any]:
    """Returns the MCP content list that carries `text`."""
    return {"content": [{"type": "text", "text": text}]}
