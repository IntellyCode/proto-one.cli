import time
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool
from pydantic import BaseModel

from jarvis.brain.confirmation import Confirmation
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text
from jarvis.sessions.recent_session import RecentSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_index import SessionIndex
from jarvis.sessions.session_messenger import SessionMessenger
from jarvis.sessions.session_registry import SessionRegistry
from jarvis.sessions.session_transcript import SessionTranscript
from jarvis.sessions.session_watcher import SessionWatcher

_SEND_SCHEMA = {
    "type": "object",
    "properties": {
        "session_id": {
            "type": "string",
            "description": "The session's id, its first 8 characters, or its name.",
        },
        "text": {"type": "string", "description": "The message, with the context it needs."},
    },
    "required": ["session_id", "text"],
}
_READ_SCHEMA = {
    "type": "object",
    "properties": {
        "session_id": _SEND_SCHEMA["properties"]["session_id"],
        "count": {
            "type": "integer",
            "minimum": 1,
            "description": "1 (the default) reads the latest assistant message; more reads that "
            "many messages, oldest first, each labelled by its writer.",
        },
        "offset": {
            "type": "integer",
            "minimum": 0,
            "description": "Messages to skip before reading, counted from the newest, or from "
            "the first with from_start. A count above 1 or an offset above 0 reads every "
            "message of the main thread.",
        },
        "from_start": {
            "type": "boolean",
            "description": "Reads forward from the session's first message.",
        },
    },
    "required": ["session_id"],
}
_RECENT_SCHEMA = {
    "type": "object",
    "properties": {
        "folder": {
            "type": "string",
            "description": "The absolute path of a project folder; given, only its sessions list.",
        },
        "count": {
            "type": "integer",
            "minimum": 1,
            "description": "The most sessions to list; 10 by default.",
        },
    },
}
_CLIP_CHARS = 4000
_OPENING_CHARS = 300

READ_BACK = (
    "This message started outside {owner}'s own words. Read it back to him, word for word where "
    "it matters, and call this tool again after his yes."
)
UNCLEAR = "{owner}'s answer is unclear; the message waits."


class PendingMessage(BaseModel):
    """A session message waiting for the owner's yes, staged at `staged_ts`."""

    text: str
    interrupt: bool
    staged_ts: float


class SessionTools:
    """The tools that reach the owner's Claude Code sessions.

    `read_tools` list, read and watch sessions and list the recent stored ones; `send_tools`
    message and interrupt them, and `tools` holds both. A message goes out at once when the turn
    System 1 answers is the owner's own
    (`asked`). Any other message waits, one per session: the reply asks System 1 to read it
    back, and a later call for the same session within `window_s` seconds sends the waiting text
    once `confirm` finds the owner's yes since it was staged; an unclear answer keeps it waiting.
    A later call with a different text, or a waiting message older than `window_s`, stages the
    new text and asks for the read-back again. A message sent at once clears the session's
    waiting message. A message or interrupt arms the session in the
    watcher before it is written, and an unreachable session disarms.
    """

    SUMMARY = (
        "- Claude Code sessions: his open sessions: list, read, watch, message, "
        "interrupt; his stored sessions: recent."
    )

    def __init__(
        self,
        registry: SessionRegistry,
        messenger: SessionMessenger,
        watcher: SessionWatcher,
        transcript: SessionTranscript,
        index: SessionIndex,
        read_max: int,
        asked: Callable[[], Awaitable[bool]],
        confirm: Callable[[float], Awaitable[Confirmation]],
        owner_label: str,
        window_s: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._registry = registry
        self._transcript = transcript
        self._index = index
        self._read_max = read_max
        self._messenger = messenger
        self._watcher = watcher
        self._asked = asked
        self._confirm = confirm
        self._owner = owner_label
        self._window_s = window_s
        self._clock = clock
        self._pending: dict[str, PendingMessage] = {}
        self.read_tools: list[SdkMcpTool[Any]] = [
            tool(
                "list_sessions",
                "Lists the owner's open Claude Code sessions with id, name, folder and status.",
                EMPTY_SCHEMA,
                READ_ONLY,
            )(self._list),
            tool(
                "sessions_recent",
                "Lists the owner's interactive Claude Code sessions, open or closed, newest "
                "first.\n"
                "\n"
                "- Each entry holds the id, title, folder, last activity, last prompt and the "
                "opening of the latest assistant text.\n"
                "- `folder` limits the list to one project; `count` bounds it, 10 by default.\n"
                "- `claude --resume <id>` finds a session from the session's own folder: open "
                "the Terminal in that folder (`terminal_run`) and run it there.",
                _RECENT_SCHEMA,
                READ_ONLY,
            )(self._recent),
            tool(
                "read_session",
                "Reads one of the owner's Claude Code sessions: the latest assistant message, or "
                "the last few messages with the writer of each.",
                _READ_SCHEMA,
                READ_ONLY,
            )(self._read),
            tool(
                "watch_session",
                "Tells you when one of the owner's Claude Code sessions finishes its current "
                "work, so you can say so; use it when he wants to hear when a session is done.",
                {
                    "type": "object",
                    "properties": {"session_id": _SEND_SCHEMA["properties"]["session_id"]},
                    "required": ["session_id"],
                },
                READ_ONLY,
            )(self._watch),
        ]
        self.send_tools: list[SdkMcpTool[Any]] = [
            tool(
                "message_session",
                "Sends a message to one of the owner's Claude Code sessions; it runs after the "
                "session's current turn.",
                _SEND_SCHEMA,
            )(self._message),
            tool(
                "interrupt_session",
                "Cancels the running turn of one of the owner's Claude Code sessions and sends it "
                "a message that runs at once.",
                _SEND_SCHEMA,
            )(self._interrupt),
        ]
        self.tools: list[SdkMcpTool[Any]] = [*self.read_tools, *self.send_tools]

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            sessions = await self._registry.list()
        except SessionFormatError as exc:
            return text(f"The session bridge needs an update: {exc}")
        return text(
            "\n".join(f"{s.session_id} {s.line()}" for s in sessions) or "No open sessions."
        )

    async def _recent(self, args: dict[str, Any]) -> dict[str, Any]:
        count = min(int(args.get("count", 10)), self._read_max)
        found = self._index.recent(args.get("folder"), count)
        if not found:
            return text("No stored sessions found.")
        return text("\n\n".join(_recent_entry(s) for s in found))

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        count = min(int(args.get("count", 1)), self._read_max)
        offset = int(args.get("offset", 0))
        from_start = bool(args.get("from_start", False))
        try:
            session = await self._registry.find(args["session_id"])
            if from_start:
                messages = self._transcript.first_messages(session, count, offset)
            else:
                messages = self._transcript.recent_messages(
                    session, count, offset, assistant_only=count == 1 and offset == 0
                )
        except SessionFormatError as exc:
            return text(f"The session bridge needs an update: {exc}")
        except LookupError as exc:
            return text(str(exc))
        if not messages:
            return text("The session holds no messages in that range.")
        if count == 1 and offset == 0 and not from_start:
            return text(_clip(messages[0][1]))
        first, last = offset + 1, offset + len(messages)
        header = (
            f"Messages {first}–{last} of the main thread, counted from the "
            f"{'start' if from_start else 'end'}."
        )
        body = "\n\n".join(f"[{label}] {_clip(msg)}" for label, msg in messages)
        return text(f"{header}\n\n{body}")

    async def _watch(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            session = await self._registry.find(args["session_id"])
            if self._watcher.watch(session):
                return text(
                    f"{session.name} is idle now; its latest reply reaches you as a session notice."
                )
        except SessionFormatError as exc:
            return text(f"The session bridge needs an update: {exc}")
        except LookupError as exc:
            return text(str(exc))
        return text(f"Watching {session.name}; its end reaches you as a session notice.")

    async def _message(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._send(args, interrupt=False))

    async def _interrupt(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._send(args, interrupt=True))

    async def _send(self, args: dict[str, Any], interrupt: bool) -> str:
        try:
            session = await self._registry.find(args["session_id"])
            message = PendingMessage(
                text=args["text"], interrupt=interrupt, staged_ts=self._clock()
            )
            if await self._asked():
                self._pending.pop(session.session_id, None)
            else:
                waiting = await self._waiting(session.session_id, message)
                if waiting is not None:
                    return waiting
                message = self._pending.pop(session.session_id)
            self._watcher.arm(session)
            try:
                return await self._messenger.send(session, message.text, message.interrupt)
            except BaseException:
                self._watcher.unarm(session.session_id)
                raise
        except SessionFormatError as exc:
            return f"The session bridge needs an update: {exc}"
        except LookupError as exc:
            return str(exc)
        except OSError as exc:
            return f"The session is unreachable, it has probably ended ({exc})."

    async def _waiting(self, session_id: str, message: PendingMessage) -> str | None:
        """Returns the reply for a message that waits, or None once the owner's yes sends it."""
        pending = self._pending.get(session_id)
        if (
            pending is None
            or pending.text != message.text
            or message.staged_ts - pending.staged_ts > self._window_s
        ):
            self._pending[session_id] = message
            return READ_BACK.format(owner=self._owner)
        if (await self._confirm(pending.staged_ts)).refusal is not None:
            return UNCLEAR.format(owner=self._owner)
        return None


def _recent_entry(session: RecentSession) -> str:
    return (
        f"{session.session_id} {session.title or '(untitled)'}\n"
        f"folder: {session.folder or '(unknown)'}\n"
        f"last active: {session.modified:%Y-%m-%d %H:%M}\n"
        f"last prompt: {_clip(session.last_prompt, _OPENING_CHARS)}\n"
        f"latest reply: {_clip(session.last_reply, _OPENING_CHARS)}"
    )


def _clip(body: str, limit: int = _CLIP_CHARS) -> str:
    if len(body) <= limit:
        return body
    return f"{body[:limit]}\n[clipped {len(body) - limit} more characters]"
