import asyncio
from collections.abc import Callable
from typing import Any

from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

SPEAK = "speak"
POLL_S = 0.05
NO_TEXT = "speak takes a text"
SPEAK_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {
            "type": "string",
            "description": "One paragraph to say aloud, with its marks: ..., —, ? and !.",
        },
    },
}


class SpeakTools:
    """The tool `speak`: the one way words reach the room.

    A call carries one paragraph in `text`; the handler answers at once with `queued as S3`. The
    line comes from `ledger`, which pairs the handler call with the stream's line by its text. The
    handler returns once `unplayed_s()` reads under `queue_s` seconds of unplayed audio, so a
    long story paces itself to its playback. A call without text answers `speak takes a text` as
    an error. A `speak` call shows as the reply text; `[Action]` lines and tool rows belong to
    the other tools.
    """

    def __init__(
        self,
        ledger: SpeechLedger,
        unplayed_s: Callable[[], float],
        queue_s: float,
    ) -> None:
        self._ledger = ledger
        self._unplayed_s = unplayed_s
        self._queue_s = queue_s

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding `speak`."""
        return [
            Tool(
                SPEAK,
                "Says one paragraph aloud in the room. Everything you say reaches the room through "
                "this tool, one paragraph per call.",
                SPEAK_SCHEMA,
                Act.LOOK,
                self._speak,
            )
        ]

    async def _speak(self, args: dict[str, Any]) -> dict[str, Any]:
        line = await self._ledger.answer(args)
        if line.text is None:
            return {**text(NO_TEXT), "is_error": True}
        while self._unplayed_s() >= self._queue_s:
            await asyncio.sleep(POLL_S)
        return text(f"queued as {line.id}")
