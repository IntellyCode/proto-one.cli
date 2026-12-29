from typing import Any

from jarvis.sessions.recent_session import RecentSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_index import SessionIndex
from jarvis.sessions.session_messenger import SessionMessenger
from jarvis.sessions.session_registry import SessionRegistry
from jarvis.sessions.session_transcript import SessionTranscript
from jarvis.sessions.session_watcher import SessionWatcher
from jarvis.tools import Act, Tool
from jarvis.tools.reply import EMPTY_SCHEMA, text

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
READ_MAX = 10
"""The most messages one `read_session` call returns."""


class SessionTools:
    """The tools that reach the owner's Claude Code sessions.

    `read_tools` list, read and watch sessions and list the recent stored ones; `send_tools`
    message and interrupt them, and `tools` holds both. A message or interrupt goes out when
    called; `watch_session` starts the session's one watch in the watcher.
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
        read_max: int = READ_MAX,
    ) -> None:
        self._registry = registry
        self._transcript = transcript
        self._index = index
        self._read_max = read_max
        self._messenger = messenger
        self._watcher = watcher
        self.read_tools: list[Tool] = [
            Tool(
                "list_sessions",
                "Lists the owner's open Claude Code sessions with id, name, folder and status.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._list,
                reads=True,
            ),
            Tool(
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
                Act.LOOK,
                self._recent,
                reads=True,
            ),
            Tool(
                "read_session",
                "Reads one of the owner's Claude Code sessions: the latest assistant message, or "
                "the last few messages with the writer of each.",
                _READ_SCHEMA,
                Act.LOOK,
                self._read,
                reads=True,
            ),
            Tool(
                "watch_session",
                "Tells you when one of the owner's Claude Code sessions reports, once; a new "
                "watch on a session replaces its earlier one.\n"
                "\n"
                "- `until: reply` fires on the session's next reply text, whether the session is "
                "busy or idle.\n"
                "- `until: idle` fires when the session finishes all its work and turns idle, with "
                "its latest report; an idle session reports at once.",
                {
                    "type": "object",
                    "properties": {
                        "session_id": _SEND_SCHEMA["properties"]["session_id"],
                        "until": {
                            "type": "string",
                            "enum": ["reply", "idle"],
                            "description": "reply: the next reply text; idle: all work done.",
                        },
                    },
                    "required": ["session_id", "until"],
                },
                Act.LOOK,
                self._watch,
                reads=True,
            ),
        ]
        self.send_tools: list[Tool] = [
            Tool(
                "message_session",
                "Sends a message to one of the owner's Claude Code sessions; it runs after the "
                "session's current turn.",
                _SEND_SCHEMA,
                Act.JUDGED,
                self._message,
            ),
            Tool(
                "interrupt_session",
                "Cancels the running turn of one of the owner's Claude Code sessions and sends it "
                "a message that runs at once.",
                _SEND_SCHEMA,
                Act.JUDGED,
                self._interrupt,
            ),
        ]
        self.tools: list[Tool] = [*self.read_tools, *self.send_tools]

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            sessions = await self._registry.list()
        except SessionFormatError as exc:
            raise ValueError(f"The session bridge needs an update: {exc}") from exc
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
            raise ValueError(f"The session bridge needs an update: {exc}") from exc
        except LookupError as exc:
            raise ValueError(str(exc)) from exc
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
            if self._watcher.watch(session, args["until"]):
                return text(
                    f"{session.name} is idle now; its latest reply reaches you as a session notice."
                )
        except SessionFormatError as exc:
            raise ValueError(f"The session bridge needs an update: {exc}") from exc
        except LookupError as exc:
            raise ValueError(str(exc)) from exc
        return text(
            f"Watching {session.name}; its {args['until']} reaches you as a session notice."
        )

    async def _message(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._send(args, interrupt=False))

    async def _interrupt(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._send(args, interrupt=True))

    async def _send(self, args: dict[str, Any], interrupt: bool) -> str:
        try:
            session = await self._registry.find(args["session_id"])
            return await self._messenger.send(session, args["text"], interrupt)
        except SessionFormatError as exc:
            raise ValueError(f"The session bridge needs an update: {exc}") from exc
        except LookupError as exc:
            raise ValueError(str(exc)) from exc
        except OSError as exc:
            raise ValueError(f"The session is unreachable, it has probably ended ({exc}).") from exc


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
