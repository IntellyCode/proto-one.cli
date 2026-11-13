import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.contracts import Intention
from jarvis.heartbeat.reading_switch import ReadingSwitch
from jarvis.ids import new_id
from jarvis.intentions.intention_store import IntentionStore

DIRECT_CURIOSITY_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {
            "type": "string",
            "description": (
                "What to read about in your own time: a topic in a few words, or the absolute "
                "path of a folder inside your folder."
            ),
        }
    },
    "required": ["subject"],
}
PAUSE_READING_SCHEMA = {
    "type": "object",
    "properties": {
        "on": {
            "type": "boolean",
            "description": "True to pause your own reading, false to start it again.",
        }
    },
    "required": ["on"],
}
OWNER_ONLY = (
    "Pausing your own reading follows the owner's own request; this one came from another voice."
)


class CuriosityTools:
    """System 1's tools over the heartbeat's own reading: `direct_curiosity` and `pause_reading`.

    `direct_curiosity` stores the subject as an open intention of kind `curiosity`; the
    heartbeat reads by the newest one until `drop_intention` closes it. A subject that starts
    with "/" names a folder, which must exist inside the root. `pause_reading` sets the
    `ReadingSwitch` when the asking turn is the owner's own.
    """

    def __init__(
        self,
        store: IntentionStore,
        switch: ReadingSwitch,
        root: Path,
        owner: Callable[[], Awaitable[bool]],
        conversation: Callable[[], tuple[str | None, str | None]],
        clock: Callable[[], float] = time.time,
    ):
        self._store = store
        self._switch = switch
        self._root = root
        self._owner = owner
        self._conversation = conversation
        self._clock = clock
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "direct_curiosity",
                "Turns your own reading in quiet moments to a topic or a folder, until it is "
                "dropped with drop_intention. After the call, say in a few words what you will "
                "read about.",
                DIRECT_CURIOSITY_SCHEMA,
            )(self._direct),
            tool(
                "pause_reading",
                "Pauses your own reading in quiet moments when the owner asks, and starts it "
                "again when the owner asks; a restart of Jarvis starts it again too.",
                PAUSE_READING_SCHEMA,
            )(self._pause),
        ]

    async def _direct(self, args: dict[str, Any]) -> dict[str, Any]:
        subject = args["subject"]
        if subject.startswith("/"):
            folder = Path(subject)
            if not (folder.is_dir() and folder.resolve().is_relative_to(self._root.resolve())):
                return _text(
                    f"{subject} is no folder inside {self._root}; name a folder inside it, or "
                    "a topic."
                )
        intention = Intention(
            intention_id=new_id("I"),
            kind="curiosity",
            text=subject,
            trigger="curiosity",
            due_ts=None,
            cue=None,
            status="open",
            created_ts=self._clock(),
            turn_id=self._conversation()[1],
        )
        await self._store.add(intention)
        return _text(
            f"Held as {intention.intention_id}: your own reading turns to {subject} until it is "
            "dropped."
        )

    async def _pause(self, args: dict[str, Any]) -> dict[str, Any]:
        if not await self._owner():
            return _text(OWNER_ONLY)
        paused = args["on"]
        if not self._switch.set(paused, self._clock()):
            if paused:
                return _text("Your own reading is already paused.")
            return _text("Your own reading already runs.")
        return _text(
            "Your own reading is paused until the owner asks you to read again."
            if paused
            else "Your own reading runs again."
        )


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
