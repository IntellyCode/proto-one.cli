from jarvis.tools import Tool


class BuiltApp:
    """One declared app, built: its tools and its summary line, as `MacTools` takes a set."""

    def __init__(self, summary: str, tools: list[Tool]):
        self.SUMMARY = summary
        self._tools = tools

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the app's tools."""
        return list(self._tools)
