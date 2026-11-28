from typing import Any

from claude_agent_sdk import SdkMcpTool


class MacTools:
    """System 1's Mac tools, composed from the app tool sets.

    `tools()` returns a fresh list of every tool of every set switched on; a set that has
    `quick_tools()` serves those in place of its tools of the same name, so System 1's
    `type_text` pastes into the app in front and its `copy_text` fills the clipboard. Each call
    builds new tool objects. `judged()` returns the names the permission classifier judges, the
    union of the `JUDGED` of the sets.
    """

    def __init__(self, sets: list[Any]):
        self._sets = sets

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of every tool of every app switched on."""
        tools: list[SdkMcpTool[Any]] = []
        for tools_set in self._sets:
            quick = {
                definition.name: definition
                for definition in getattr(tools_set, "quick_tools", list)()
            }
            tools += [quick.get(definition.name, definition) for definition in tools_set.tools()]
        return tools

    def judged(self) -> frozenset[str]:
        """Returns the union of the `JUDGED` names of every set."""
        return frozenset().union(*(tools_set.JUDGED for tools_set in self._sets))

    def summary(self) -> list[str]:
        """Returns the summary line of each set, in set order, as a `- ` bullet."""
        return [f"- {tools_set.SUMMARY}" for tools_set in self._sets if tools_set.SUMMARY]
