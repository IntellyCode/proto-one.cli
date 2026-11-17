import json
from typing import Any

from jarvis.sdk.tool_call import ToolCall


class StepLine:
    """The one line that records one tool call of a worker."""

    @staticmethod
    def of(call: ToolCall) -> str:
        """Returns the line that names `call` and carries its input, every `password` as `***`."""
        data = call.input
        match call.name:
            case "Read" | "Edit" | "Write":
                return f"{call.name} {data.get('file_path', '')}"
            case "Bash":
                return f"Bash {data.get('command', '')}"
            case "Grep":
                return f"Grep {data.get('pattern', '')} in {data.get('path') or '.'}"
            case "Glob":
                return f"Glob {data.get('pattern', '')}"
            case "WebFetch":
                return f"WebFetch {data.get('url', '')}"
            case "WebSearch":
                return f"WebSearch {data.get('query', '')}"
            case _:
                return f"{call.name} {json.dumps(_masked(data), sort_keys=True)}"


def _masked(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: "***" if key == "password" else _masked(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_masked(item) for item in value]
    return value
