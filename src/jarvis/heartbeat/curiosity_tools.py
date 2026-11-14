import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.contracts import Intention
from jarvis.heartbeat.reading_switch import ReadingSwitch
from jarvis.heartbeat.steer import Steer
from jarvis.heartbeat.steers import Steers
from jarvis.ids import new_id
from jarvis.intentions.intention_store import IntentionStore

DIRECT_CURIOSITY_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {
            "type": "string",
            "description": (
                "The idea to read around in your own time: a topic, a book or a theme in a "
                "few words, or the absolute path of a folder inside your folder."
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
CURIOSITY_STATE_SCHEMA = {"type": "object", "properties": {}}
OWNER_ONLY = (
    "Pausing your own reading follows the owner's own request; this one came from another voice."
)
READ_ONLY = ToolAnnotations(readOnlyHint=True)


class CuriosityTools:
    """System 1's tools over the heartbeat's own reading: `direct_curiosity`, `pause_reading`.

    `curiosity_state` returns the standing and recently closed steers. `direct_curiosity` stores
    the subject as an open intention of kind `curiosity`, a steer that `Steers` gives a life; a
    subject that starts with "/" names a folder, which must exist inside the root. `pause_reading`
    sets the `ReadingSwitch` when the asking turn is the owner's own.
    """

    def __init__(
        self,
        store: IntentionStore,
        switch: ReadingSwitch,
        steers: Steers,
        root: Path,
        owner: Callable[[], Awaitable[bool]],
        conversation: Callable[[], tuple[str | None, str | None]],
        clock: Callable[[], float] = time.time,
    ):
        self._store = store
        self._switch = switch
        self._steers = steers
        self._root = root
        self._owner = owner
        self._conversation = conversation
        self._clock = clock
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "direct_curiosity",
                "Turns part of your own reading in quiet moments, the heartbeat, toward an idea: "
                "you start with the material nearest it, read around it through what that material "
                "leads to, and keep the rest of your reading free. The idea fades over the days "
                "and closes once its material runs dry; drop_intention closes it at once. After "
                "the call, say in a few words what you will read around.",
                DIRECT_CURIOSITY_SCHEMA,
            )(self._direct),
            tool(
                "pause_reading",
                "Pauses your own reading in quiet moments, the heartbeat, when the owner asks, and "
                "starts it again when the owner asks; a restart of Jarvis starts it again too.",
                PAUSE_READING_SCHEMA,
            )(self._pause),
            tool(
                "curiosity_state",
                "Tells how your own reading in quiet moments, the heartbeat, is steered: each idea "
                "that stands, how strong it still is and what you read for it, and the ideas that "
                "closed in the last two weeks with the reason. Call it when someone asks what you "
                "are reading about.",
                CURIOSITY_STATE_SCHEMA,
                READ_ONLY,
            )(self._state),
        ]

    async def _direct(self, args: dict[str, Any]) -> dict[str, Any]:
        subject = args["subject"]
        if subject.startswith("/"):
            folder = Path(subject)
            if not await asyncio.to_thread(self._inside_root, folder):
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
        standing = await self._steers.standing()
        return _text(
            f"Held as {intention.intention_id}: part of your reading now leans toward {subject} "
            "and the material around it. The ideas your reading leans toward: "
            f"{'; '.join(steer.subject for steer in standing)}."
        )

    async def _state(self, args: dict[str, Any]) -> dict[str, Any]:
        now = self._clock()
        standing = await self._steers.standing()
        closed = await self._steers.recent()
        if not standing and not closed:
            return _text(
                "Your reading ranges freely over the wikis and the recent documents in your "
                "folder, with every read undirected."
            )
        lines: list[str] = []
        if standing:
            lines.append("Standing:")
            for steer in standing:
                age = (now - steer.created_ts) / 86_400
                line = (
                    f"{steer.intention_id} | {steer.subject} | {age:.1f} days old, strength "
                    f"{steer.weight:.2f} | {steer.total_reads} reads, "
                    f"{steer.on_idea_reads} on the idea"
                )
                if steer.reads:
                    line += f" | latest: {steer.reads[-1].page}"
                lines.append(line)
        if closed:
            lines.append("Closed in the last two weeks:")
            for steer in closed:
                ago = (now - steer.closed_ts) / 86_400
                lines.append(
                    f"{steer.intention_id} | {steer.subject} | closed {ago:.1f} days ago: "
                    f"{_closed_reason(steer)}"
                )
        return _text("\n".join(lines))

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

    def _inside_root(self, folder: Path) -> bool:
        return folder.is_dir() and folder.resolve().is_relative_to(self._root.resolve())


def _closed_reason(steer: Steer) -> str:
    if steer.closed == "faded":
        return "it faded with time"
    if steer.closed == "dry":
        return f"its material ran dry after {steer.total_reads} reads"
    return "it was dropped"


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
