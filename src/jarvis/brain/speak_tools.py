import asyncio
from collections.abc import Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.brain.speech_notice import SpeechNotice
from jarvis.sdk.tool_reply import text

SPEAK = "speak"
POLL_S = 0.05
SPEAK_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {
            "type": "string",
            "description": "One paragraph to say aloud, with its marks: ..., —, ? and !.",
        },
        "repeat": {
            "type": "string",
            "description": "The id of an earlier line, such as S3, to say again.",
        },
    },
}


class SpeakTools:
    """The tool `speak`: the one way words reach the room.

    A call carries one paragraph in `text`, or the id of an earlier line in `repeat`; the handler
    answers at once with what happened to the line: `queued as S3` or `held as S4`. The line
    comes from `ledger`, which pairs the handler call with the stream's line by its text or its
    repeat id. A queued line returns once `unplayed_s()` reads under `queue_s` seconds of
    unplayed audio, so a long story paces itself to its playback. A `repeat` of an unknown id
    answers `No line S<n>` as an error. A `speak` call shows as the reply text; `[Action]` lines
    and tool rows belong to the other tools.
    """

    def __init__(
        self,
        ledger: SpeechLedger,
        notice: SpeechNotice,
        unplayed_s: Callable[[], float],
        queue_s: float,
    ) -> None:
        self._ledger = ledger
        self._notice = notice
        self._unplayed_s = unplayed_s
        self._queue_s = queue_s

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding `speak`."""
        return [
            tool(
                SPEAK,
                "Says one paragraph aloud in the room. Everything you say reaches the room through "
                "this tool, one paragraph per call. `repeat` says an earlier line again.",
                SPEAK_SCHEMA,
            )(self._speak)
        ]

    async def _speak(self, args: dict[str, Any]) -> dict[str, Any]:
        line = await self._ledger.answer(args)
        if line.text is None:
            return {**text(self._notice.unknown(line.repeat_of)), "is_error": True}
        if line.status == "queued":
            while self._unplayed_s() >= self._queue_s:
                await asyncio.sleep(POLL_S)
        return text(self._notice.result(line))
