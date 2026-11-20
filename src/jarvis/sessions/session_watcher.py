import asyncio
import time

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.contracts.events import SessionBridgeFault, SessionFinished
from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_registry import SessionRegistry
from jarvis.sessions.session_transcript import SessionTranscript
from jarvis.watch import DirectoryWatch

_RUNNING = ("busy", "waiting")


class SessionWatcher:
    """Publishes `SessionFinished` when a session that Jarvis messaged turns from busy to idle.

    `arm` follows a session from the moment Jarvis sends it a message or interrupt; the watch
    covers the registry files of armed sessions only. When an armed session turns idle and the turn
    opened with Jarvis's message, the watcher publishes the final report once per turn (the id of
    the last published turn's final entry is held in memory) and disarms the session. A session
    stays armed until it reaches idle, which is when its queue is empty. A turn the owner typed
    stays silent. `arm_open_turns` arms the busy sessions whose current turn Jarvis opened.

    The watcher polls the registry when `events` reports a change in an armed file, and every
    `resync_s` seconds while a session is armed. A format mismatch publishes one
    `SessionBridgeFault` per distinct reason, and the watcher keeps polling.
    """

    def __init__(
        self,
        registry: SessionRegistry,
        transcript: SessionTranscript,
        bus: EventBus,
        events: DirectoryWatch,
        resync_s: float,
    ) -> None:
        self._registry = registry
        self._transcript = transcript
        self._bus = bus
        self._events = events
        self._resync_s = resync_s
        self._status: dict[str, str] = {}
        self._pids: dict[str, int] = {}
        self._fault: str | None = None
        self._published: dict[str, str] = {}

    async def run(self) -> None:
        """Polls the registry on each change notice and every `resync_s` seconds until cancelled."""
        try:
            self._events.start()
            await self.arm_open_turns()
            while True:
                await self.poll()
                await self._events.wait(self._resync_s)
        finally:
            self._events.stop()

    def arm(self, session: ClaudeSession) -> None:
        """Follows `session` until it reaches idle."""
        if session.session_id not in self._pids:
            self._status[session.session_id] = session.status
        self._pids[session.session_id] = session.pid
        self._watch()

    def unarm(self, session_id: str) -> None:
        """Stops following `session_id`."""
        self._drop(session_id)
        self._watch()

    async def arm_open_turns(self) -> None:
        """Arms every busy session whose current turn Jarvis opened."""
        try:
            for session in await self._registry.list():
                if session.status in _RUNNING and await asyncio.to_thread(
                    self._transcript.started_by_jarvis, session
                ):
                    self.arm(session)
        except SessionFormatError as exc:
            self._report(exc)

    async def poll(self) -> None:
        """Reads the registry once when a session is armed and publishes what finished."""
        if not self._pids:
            return
        try:
            sessions = [s for s in await self._registry.list() if s.session_id in self._pids]
            finished = {
                s.session_id: await asyncio.to_thread(self._final, s)
                for s in sessions
                if s.status == "idle" and self._status.get(s.session_id) in _RUNNING
            }
        except SessionFormatError as exc:
            self._report(exc)
            return
        self._fault = None
        for session_id in self._pids.keys() - {s.session_id for s in sessions}:
            self._drop(session_id)
        for session in sessions:
            report, turn_id = finished.get(session.session_id, ("", ""))
            if report and turn_id != self._published.get(session.session_id):
                self._published[session.session_id] = turn_id
                self._bus.publish(
                    SessionFinished(
                        ts=time.time(),
                        session_id=session.session_id,
                        name=session.name,
                        cwd=session.cwd,
                        report=report,
                    )
                )
            self._status[session.session_id] = session.status
            if session.session_id in finished:
                self._drop(session.session_id)
        self._watch()

    def _drop(self, session_id: str) -> None:
        self._pids.pop(session_id, None)
        self._status.pop(session_id, None)

    def _watch(self) -> None:
        self._events.set_files({f"{pid}.json" for pid in self._pids.values()})

    def _report(self, exc: SessionFormatError) -> None:
        if exc.reason != self._fault:
            self._fault = exc.reason
            logger.warning("Session bridge fault: {}", exc)
            self._bus.publish(SessionBridgeFault(ts=time.time(), reason=str(exc)))

    def _final(self, session: ClaudeSession) -> tuple[str, str]:
        if not self._transcript.started_by_jarvis(session):
            return ("", "")
        return (
            self._transcript.final_report(session),
            self._transcript.final_report_id(session),
        )
