from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text
from jarvis.sessions.session_format_error import SessionFormatError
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
_CLIP_CHARS = 4000


class SessionTools:
    """The tools that reach the owner's Claude Code sessions.

    A message or interrupt arms the session in the watcher before it is written, and an
    unreachable session disarms.
    """

    def __init__(
        self,
        registry: SessionRegistry,
        messenger: SessionMessenger,
        watcher: SessionWatcher,
        transcript: SessionTranscript,
        read_max: int,
    ) -> None:
        self._registry = registry
        self._transcript = transcript
        self._read_max = read_max
        self._messenger = messenger
        self._watcher = watcher
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "list_sessions",
                "Lists the owner's open Claude Code sessions with id, name, folder and status.",
                EMPTY_SCHEMA,
                READ_ONLY,
            )(self._list),
            tool(
                "read_session",
                "Reads one of the owner's Claude Code sessions: the latest assistant message, or "
                "the last few messages with the writer of each.",
                _READ_SCHEMA,
                READ_ONLY,
            )(self._read),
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

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            sessions = await self._registry.list()
        except SessionFormatError as exc:
            return text(f"The session bridge needs an update: {exc}")
        return text(
            "\n".join(f"{s.session_id} {s.line()}" for s in sessions) or "No open sessions."
        )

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

    async def _message(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._send(args, interrupt=False))

    async def _interrupt(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._send(args, interrupt=True))

    async def _send(self, args: dict[str, Any], interrupt: bool) -> str:
        try:
            session = await self._registry.find(args["session_id"])
            self._watcher.arm(session)
            try:
                return await self._messenger.send(session, args["text"], interrupt)
            except BaseException:
                self._watcher.unarm(session.session_id)
                raise
        except SessionFormatError as exc:
            return f"The session bridge needs an update: {exc}"
        except LookupError as exc:
            return str(exc)
        except OSError as exc:
            return f"The session is unreachable, it has probably ended ({exc})."


def _clip(body: str) -> str:
    if len(body) <= _CLIP_CHARS:
        return body
    return f"{body[:_CLIP_CHARS]}\n[clipped {len(body) - _CLIP_CHARS} more characters]"
