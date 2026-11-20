import asyncio
import time

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.contracts.events import SessionBridgeFault, SessionFinished
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_registry import SessionRegistry
from jarvis.sessions.session_transcript import SessionTranscript


class SessionWatcher:
    """Publishes `SessionFinished` when one of the owner's sessions turns from busy to idle.

    A format mismatch publishes one `SessionBridgeFault` per distinct reason, and the watcher
    keeps polling.
    """

    def __init__(
        self,
        registry: SessionRegistry,
        transcript: SessionTranscript,
        bus: EventBus,
        poll_s: float,
    ) -> None:
        self._registry = registry
        self._transcript = transcript
        self._bus = bus
        self._poll_s = poll_s
        self._status: dict[str, str] = {}
        self._fault: str | None = None

    async def run(self) -> None:
        """Polls the registry every `poll_s` seconds until cancelled."""
        while True:
            await self.poll()
            await asyncio.sleep(self._poll_s)

    async def poll(self) -> None:
        """Reads the registry once and publishes what changed."""
        try:
            sessions = await self._registry.list()
            finished = {
                s.session_id: await asyncio.to_thread(self._transcript.final_report, s)
                for s in sessions
                if s.status == "idle" and self._status.get(s.session_id) in ("busy", "waiting")
            }
        except SessionFormatError as exc:
            if exc.reason != self._fault:
                self._fault = exc.reason
                logger.warning("Session bridge fault: {}", exc)
                self._bus.publish(SessionBridgeFault(ts=time.time(), reason=str(exc)))
            return
        self._fault = None
        for session in sessions:
            if session.session_id in finished:
                self._bus.publish(
                    SessionFinished(
                        ts=time.time(),
                        session_id=session.session_id,
                        name=session.name,
                        cwd=session.cwd,
                        report=finished[session.session_id],
                    )
                )
        self._status = {s.session_id: s.status for s in sessions}
