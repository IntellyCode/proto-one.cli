import asyncio
import json
import time
from collections.abc import Callable

from loguru import logger

from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_registry import SessionRegistry

PEER_LABEL = "jarvis"
LOOK_S = 0.25
START_WAIT_S = 3.0
"""How long a sent message watches whether the session starts its turn, in seconds."""


class SessionMessenger:
    """Writes peer messages to a session's socket and watches the receiver's status.

    Each message opens with the header `Message from Jarvis, for <owner>:` on its own line, the
    transport header that the owner's CLAUDE.md section recognises. The status is read at once
    and then every `LOOK_S` seconds for up to `start_wait_s` seconds.
    """

    def __init__(
        self, registry: SessionRegistry, owner: str, start_wait_s: float = START_WAIT_S
    ) -> None:
        self._registry = registry
        self._owner = owner
        self._start_wait_s = start_wait_s

    async def send(self, session: ClaudeSession, text: str, interrupt: bool) -> str:
        """Writes one message line to the session's socket.

        Args:
            session: The receiving session.
            text: The message.
            interrupt: True adds `"priority":"now"`, which cancels the running turn.

        Returns:
            What the registry status shows within `start_wait_s`: the turn started, the message
            waits for the owner's approval in the session's window, the message is queued, or the
            interrupt ended the turn.

        Raises:
            OSError: The socket is absent or refuses the connection.
            SessionFormatError: A registry entry departs from the schema.
        """
        if session.socket_path is None:
            raise ConnectionError(f"{session.name} has no messaging socket")
        line: dict[str, object] = {
            "type": "user",
            "from": PEER_LABEL,
            "message": {
                "role": "user",
                "content": f"Message from Jarvis, for {self._owner}:\n{text}",
            },
        }
        if interrupt:
            line["priority"] = "now"
        _, writer = await asyncio.open_unix_connection(session.socket_path)
        try:
            writer.write(json.dumps(line).encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
        logger.debug(
            "Message sent: session={} chars={} interrupt={}",
            session.session_id,
            len(text),
            interrupt,
        )
        try:
            if interrupt:
                return await self._interrupted(session)
            if session.status == "idle":
                return await self._started(session)
        except LookupError:
            return "Sent. The session closed right after the message arrived."
        return (
            "Sent. The session is mid-turn: the message is queued and runs when the current turn "
            "ends, or waits for the owner's approval in that session's window when the session "
            "skips permission prompts."
        )

    async def _started(self, session: ClaudeSession) -> str:
        if await self._turn_started(session):
            return "Sent. The turn has started."
        return (
            "Sent. The message waits for the owner's approval in that session's window; Claude "
            "Code holds outside messages for sessions in bypass-permissions mode."
        )

    async def _interrupted(self, session: ClaudeSession) -> str:
        if session.status != "busy":
            if await self._turn_started(session):
                return "Sent. The session was idle and the message started a turn."
            return (
                "Sent. The session was idle: the message started a turn, or waits for the "
                "owner's approval in that session's window."
            )
        if await self._watch(session, lambda s: s.status != "busy"):
            return "Sent. The running turn was interrupted."
        return f"Sent. The session is still busy after {self._start_wait_s:g} seconds."

    async def _turn_started(self, before: ClaudeSession) -> bool:
        """True when the status is busy or waiting, or its update time advanced past `before`."""

        def started(now: ClaudeSession) -> bool:
            if now.status != "idle":
                return True
            return (
                before.status_updated_at is not None
                and now.status_updated_at is not None
                and now.status_updated_at > before.status_updated_at
            )

        return await self._watch(before, started)

    async def _watch(self, session: ClaudeSession, done: Callable[[ClaudeSession], bool]) -> bool:
        deadline = time.monotonic() + self._start_wait_s
        while True:
            if done(await self._registry.find(session.session_id)):
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(LOOK_S)
