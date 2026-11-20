from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_messenger import SessionMessenger
from jarvis.sessions.session_registry import SessionRegistry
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


class SessionTools:
    """The tools that reach the owner's Claude Code sessions.

    A message or interrupt arms the session in the watcher before it is written, and an
    unreachable session disarms.
    """

    def __init__(
        self, registry: SessionRegistry, messenger: SessionMessenger, watcher: SessionWatcher
    ) -> None:
        self._registry = registry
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
