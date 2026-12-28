import asyncio
import time
from typing import Literal

from loguru import logger
from pydantic import BaseModel

from jarvis.bus.event_bus import EventBus
from jarvis.contracts.events import Notice
from jarvis.contracts.records import ClaudeSession, SignalLine
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_registry import SessionRegistry
from jarvis.sessions.session_transcript import SessionTranscript
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.watch import DirectoryWatch

NO_REPLY = "The session finished without a reply."
NEWS_S = 1800.0
LEADS = {
    "reply": "replied",
    "done": "finished all its work",
    "both": "replied and finished all its work",
}


class _Watch(BaseModel):
    session: ClaudeSession
    until: Literal["reply", "idle"]
    baseline: str
    status: str


class SessionWatcher:
    """Publishes a `Notice` for each watched session that replies or finishes.

    The notice is the line `[Session <name>] <lead>: <report>`, whose lead tells the stage: a
    reply while the session works on (`reply`), a closed session (`done`), or the reply of a
    session that is idle or has finished all its work (`both`).

    `watch(session, until)` holds one watch per session; a new watch on a session replaces its
    earlier one (mode and baseline) and logs one DEBUG line. A watch publishes once and ends.
    `until="reply"` publishes when the transcript's newest reply id differs from the id on
    record when the watch started, whether the session is busy (stage `reply`) or idle (stage
    `both`). `until="idle"` publishes the newest reply (stage `both`) when the session turns from
    busy to idle, and at once when the session is idle at the call; a session that turns idle
    with no reply since the watch started publishes `NO_REPLY`. A watched session that closes
    publishes a `done` notice that says so.

    The watcher polls the registry when `events` reports a change in a watched file and every
    `resync_s` seconds while a session is watched. A format mismatch publishes one
    `[Status]` notice per distinct reason, and the watcher keeps polling.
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
        self._watches: dict[str, _Watch] = {}
        self._fault: str | None = None

    async def run(self) -> None:
        """Polls the registry on each change notice and every `resync_s` seconds until cancelled."""
        try:
            self._events.start()
            while True:
                await self.poll()
                await self._events.wait(self._resync_s)
        finally:
            self._events.stop()

    def watch(self, session: ClaudeSession, until: Literal["reply", "idle"]) -> bool:
        """Starts the one watch of `session`, replacing its earlier watch.

        Returns:
            True when `until` is `idle`, the session is idle and its latest report was published
            at once.
        """
        sid = session.session_id
        if until == "idle" and session.status == "idle":
            self._drop(sid)
            self._publish(session, "both", self._transcript.final_report(session) or NO_REPLY)
            return True
        if sid in self._watches:
            logger.debug("Watch replaced: session={} until={}", sid, until)
        self._watches[sid] = _Watch(
            session=session,
            until=until,
            baseline=self._transcript.final_report_id(session),
            status=session.status,
        )
        logger.debug("Watch started: session={} until={} status={}", sid, until, session.status)
        self._set_files()
        return False

    async def poll(self) -> None:
        """Reads the registry once when a session is watched and publishes what finished."""
        if not self._watches:
            return
        try:
            sessions = [s for s in await self._registry.list() if s.session_id in self._watches]
            reports = {s.session_id: await asyncio.to_thread(self._read, s) for s in sessions}
        except SessionFormatError as exc:
            self._report(exc)
            return
        for exc in self._registry.faults:
            self._report(exc)
        if not self._registry.faults:
            self._fault = None
        for sid in self._watches.keys() - {s.session_id for s in sessions}:
            self._publish(self._watches[sid].session, "done", "The session closed.")
            self._drop(sid)
        for session in sessions:
            watch = self._watches[session.session_id]
            report_id, report = reports[session.session_id]
            flipped = session.status == "idle" and watch.status != "idle"
            watch.status = session.status
            if watch.until == "reply":
                if report and report_id != watch.baseline:
                    self._publish(session, "both" if session.status == "idle" else "reply", report)
                    self._drop(session.session_id)
            elif flipped:
                fresh = report and report_id != watch.baseline
                self._publish(session, "both", report if fresh else NO_REPLY)
                self._drop(session.session_id)
        self._set_files()

    def _read(self, session: ClaudeSession) -> tuple[str, str]:
        return (
            self._transcript.final_report_id(session),
            self._transcript.final_report(session),
        )

    def _publish(self, session: ClaudeSession, stage: str, report: str) -> None:
        logger.debug(
            "Watch fired: session={} stage={} chars={}",
            session.session_id,
            stage,
            len(report),
        )
        text = f"{LEADS[stage]}: {report}" if report else LEADS[stage]
        line = SignalLine(tag="Session", label=session.name, text=text)
        self._notify(session.session_id, line)

    def _notify(self, subject: str, line: SignalLine, instance: str | None = None) -> None:
        now = time.time()
        self._bus.publish(
            Notice(
                ts=now,
                key=f"{subject}@{now if instance is None else instance}",
                kind="session",
                text=SignalRenderer().render([line]),
                expires_ts=now + NEWS_S,
            )
        )

    def _drop(self, session_id: str) -> None:
        self._watches.pop(session_id, None)
        self._set_files()

    def _set_files(self) -> None:
        files = {f"{w.session.pid}.json" for w in self._watches.values()}
        files |= {str(self._transcript.path(w.session)) for w in self._watches.values()}
        self._events.set_files(files)

    def _report(self, exc: SessionFormatError) -> None:
        if exc.reason != self._fault:
            self._fault = exc.reason
            logger.warning("Session bridge fault: {}", exc)
            text = f"The session bridge needs an update: {exc}"
            self._notify("bridge", SignalLine(tag="Status", label=None, text=text), str(exc))
