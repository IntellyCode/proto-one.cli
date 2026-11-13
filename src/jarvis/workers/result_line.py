from jarvis.sdk.tool_outcome import ToolOutcome

RESULT_LINES = 6
RESULT_WIDTH = 240


class ResultLine:
    """The compact form of one tool result, as the worker view shows it."""

    @staticmethod
    def of(name: str, outcome: ToolOutcome) -> str:
        """Returns `name: ` and the result's first `RESULT_LINES` lines.

        Each line is folded at `RESULT_WIDTH` characters, and the count of the lines after
        them follows.
        """
        lines = outcome.text.splitlines()
        if not lines:
            return f"{name}: (empty)"
        head = [
            line if len(line) <= RESULT_WIDTH else line[:RESULT_WIDTH] + "…"
            for line in lines[:RESULT_LINES]
        ]
        text = f"{name}: " + "\n".join(head)
        more = len(lines) - len(head)
        return f"{text}\n… {more} more lines" if more else text
