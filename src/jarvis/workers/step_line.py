import json

from jarvis.sdk.tool_call import ToolCall


class StepLine:
    """The one line that records one tool call of a worker."""

    @staticmethod
    def of(call: ToolCall) -> str:
        """Returns the line that names `call` and carries the whole value of its input."""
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
                return f"{call.name} {json.dumps(data, sort_keys=True)}"
