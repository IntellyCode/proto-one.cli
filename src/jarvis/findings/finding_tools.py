import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

if TYPE_CHECKING:
    from jarvis.findings.finding_shelf import FindingShelf

WAITING_THOUGHTS_SCHEMA = {"type": "object", "properties": {}}

READ_ONLY = ToolAnnotations(readOnlyHint=True)


class FindingTools:
    """The finding tool `waiting_thoughts` over a `FindingShelf`."""

    def __init__(
        self,
        shelf: "FindingShelf",
        ago: Callable[[float, float], str],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._shelf = shelf
        self._ago = ago
        self._clock = clock
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "waiting_thoughts",
                "Returns the findings and thoughts of yours that wait for their moment, for "
                "when someone asks what is on your mind.",
                WAITING_THOUGHTS_SCHEMA,
                READ_ONLY,
            )(self._waiting_thoughts),
        ]

    async def _waiting_thoughts(self, args: dict[str, Any]) -> dict[str, Any]:
        findings = await self._shelf.waiting(None)
        if not findings:
            return _text("Nothing waits on your mind right now.")
        now = self._clock()
        return _text(
            "\n".join(
                f"{finding.text} (from "
                f"{'your reading' if finding.source == 'heartbeat' else 'your own reflection'}, "
                f"{self._ago(finding.created_ts, now)})"
                for finding in findings
            )
        )


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
