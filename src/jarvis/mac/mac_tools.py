from typing import Any

from jarvis.tools import Tool


class MacTools:
    """The Mac tools, composed from the app tool sets.

    `tools()` returns a fresh list of every tool of every set switched on, in set order.
    """

    def __init__(self, sets: list[Any]):
        self._sets = sets

    def tools(self) -> list[Tool]:
        """Returns a fresh list of every tool of every app switched on."""
        return [tool for tools_set in self._sets for tool in tools_set.tools()]

    def summary(self) -> list[str]:
        """Returns the summary line of each set, in set order, as a `- ` bullet."""
        return [f"- {tools_set.SUMMARY}" for tools_set in self._sets if tools_set.SUMMARY]
