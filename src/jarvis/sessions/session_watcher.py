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

NO_REPLY = "The session finished without a reply."


class SessionWatcher:
    """Publishes `SessionFinished` for a session Jarvis messaged: its reply, then its completion.

    `arm` follows a session from the moment Jarvis sends it a message or interrupt; the watch
    covers the registry file and the transcript file of armed sessions only. A turn ends when the
    session turns from busy to idle, or when its transcript's last record is a `turn_duration`
    entry (a session with background work running stays busy past that record). The watcher
    reads the turn that holds the last message Jarvis sent (`SessionTranscript.jarvis_turn`),
    wherever turns that peers, task notifications or the owner started after it put it, and
    publishes that turn's report once per turn when the turn has ended (the id of the last
    published report entry is held in memory, and the reply already on record when `arm` runs
    counts as reported). An armed session that leaves the watch with no new report logs one
    INFO line. A session that is idle at that
    moment gets one notice (stage `both`) and disarms. A session with background work still
    running gets a `reply` notice and stays armed; its later idle flip publishes a `done` notice
    that carries the final assistant text when it changed since the reply, then disarms. A turn
    the owner typed stays silent. A turn end that arrives while the status is busy waits up to
    `idle_grace_s` seconds for the idle flip, so a session without background work gets one
    `both` notice. A session that closes while waiting for its `done` publishes a `done` notice
    that says the session closed and carries its final text when it changed. `arm_open_turns`
    arms the busy sessions whose current turn holds Jarvis's message and keeps a session whose
    reply is already reported waiting for its `done`. A watched session that closes publishes the
    closing notice, and one whose turn ends without assistant text publishes a `both` notice that
    says it finished without a reply. A session both armed and watched publishes its armed
    notices and the watch's idle notice, each once. `watch` follows a busy session until its
    next idle flip, records the report on record at that moment as stale, and publishes one
    `both` notice with the Jarvis turn's report when a newer one appeared, else with the
    latest turn's final report; a session that is idle when `watch` is called publishes at once
    with the reply to Jarvis's last message when no turn the owner typed followed it, and with
    its latest report otherwise. The watched ids live in their own set, cleared on publish or
    when the session drops.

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
        idle_grace_s: float,
    ) -> None:
        self._registry = registry
        self._transcript = transcript
        self._bus = bus
        self._events = events
        self._resync_s = resync_s
        self._idle_grace_s = idle_grace_s
        self._grace: dict[str, float] = {}
        self._status: dict[str, str] = {}
        self._pids: dict[str, int] = {}
        self._armed: dict[str, ClaudeSession] = {}
        self._stale: dict[str, str] = {}
        self._fault: str | None = None
        self._published: dict[str, str] = {}
        self._replied: dict[str, str] = {}
        self._watched: set[str] = set()

    async def run(self) -> None:
        """Polls the registry on each change notice and every `resync_s` seconds until cancelled."""
        try:
            self._events.start()
            await self.arm_open_turns()
            while True:
                await self.poll()
                await self._events.wait(self._wait_s())
        finally:
            self._events.stop()

    def _wait_s(self) -> float:
        now = time.monotonic()
        return min([self._resync_s, *(max(t - now, 0.0) for t in self._grace.values())])

    def arm(self, session: ClaudeSession) -> None:
        """Follows `session` until its next turn ends; a turn that already ended is not reported."""
        if session.session_id not in self._pids:
            turn = self._transcript.jarvis_turn(session)
            self._stale[session.session_id] = turn.report_id if turn else ""
        self._follow(session)

    def watch(self, session: ClaudeSession) -> bool:
        """Publishes `session`'s next idle flip, whatever its turn holds.

        Returns:
            True when the session is idle and its latest report was published at once.
        """
        if session.status == "idle":
            turn = self._transcript.jarvis_turn(session)
            if turn is not None and turn.report and not turn.owner_after:
                report = turn.report
            else:
                report = self._transcript.final_report(session)
            self._publish(session, "both", report or NO_REPLY)
            return True
        if session.session_id not in self._pids:
            turn = self._transcript.jarvis_turn(session)
            self._stale[session.session_id] = (
                turn.report_id if turn else self._transcript.final_report_id(session)
            )
        self._watched.add(session.session_id)
        self._follow(session)
        return False

    def _follow(self, session: ClaudeSession) -> None:
        if session.session_id not in self._pids:
            self._status[session.session_id] = session.status
        self._pids[session.session_id] = session.pid
        self._armed[session.session_id] = session
        self._watch()

    def unarm(self, session_id: str) -> None:
        """Stops following `session_id`."""
        self._drop(session_id)
        self._watch()

    async def arm_open_turns(self) -> None:
        """Arms every busy session whose current turn holds Jarvis's message.

        A turn that already ended at startup counts as reported; the next turn to end publishes.
        """
        try:
            for session in await self._registry.list():
                if session.status != "idle" and await asyncio.to_thread(
                    self._transcript.holds_jarvis_message, session
                ):
                    self._follow(session)
                    if await asyncio.to_thread(self._transcript.turn_ended, session):
                        self._published[session.session_id] = await asyncio.to_thread(
                            self._transcript.final_report_id, session
                        )
                        self._replied[session.session_id] = await asyncio.to_thread(
                            self._transcript.final_report, session
                        )
        except SessionFormatError as exc:
            self._report(exc)

    async def poll(self) -> None:
        """Reads the registry once when a session is armed and publishes what finished."""
        if not self._pids:
            return
        try:
            sessions = [s for s in await self._registry.list() if s.session_id in self._pids]
            results = {
                s.session_id: await asyncio.to_thread(self._check, s)
                for s in sessions
                if s.session_id not in self._replied
            }
            done_text = {
                s.session_id: await asyncio.to_thread(self._transcript.final_report, s)
                for s in sessions
                if s.session_id in self._replied and s.status == "idle"
            }
        except SessionFormatError as exc:
            self._report(exc)
            return
        for exc in self._registry.faults:
            self._report(exc)
        if not self._registry.faults:
            self._fault = None
        for session_id in self._pids.keys() - {s.session_id for s in sessions}:
            await self._close(session_id)
        for session in sessions:
            sid = session.session_id
            if sid in self._replied:
                if session.status == "idle":
                    text = done_text[sid]
                    self._publish(session, "done", "" if text == self._replied[sid] else text)
                    self._drop(sid)
                continue
            flipped, report, turn_id = results[sid]
            if flipped and not report and sid in self._watched:
                self._publish(session, "both", NO_REPLY)
                self._drop(sid)
                continue
            fresh = bool(report) and turn_id != self._published.get(sid)
            if fresh and session.status != "idle":
                deadline = self._grace.setdefault(sid, time.monotonic() + self._idle_grace_s)
                if time.monotonic() < deadline:
                    self._status[sid] = session.status
                    continue
            if fresh:
                self._grace.pop(sid, None)
                self._published[sid] = turn_id
                if session.status == "idle":
                    self._publish(session, "both", report)
                else:
                    self._publish(session, "reply", report)
                    self._replied[sid] = report
            self._status[sid] = session.status
            if (flipped or fresh) and sid not in self._replied:
                if not fresh:
                    logger.info("Session {} leaves the watch with no new report", session.name)
                self._drop(sid)
        self._watch()

    async def _close(self, session_id: str) -> None:
        session = self._armed.get(session_id)
        if session is not None and session_id in self._watched and session_id not in self._replied:
            self._publish(session, "done", "The session closed.")
        elif session is not None and session_id in self._replied:
            try:
                text = await asyncio.to_thread(self._transcript.final_report, session)
            except SessionFormatError as exc:
                self._report(exc)
                text = self._replied[session_id]
            changed = f" Its final text: {text}" if text != self._replied[session_id] else ""
            self._publish(session, "done", f"The session closed.{changed}")
        self._drop(session_id)

    def _publish(self, session: ClaudeSession, stage: str, report: str) -> None:
        self._bus.publish(
            SessionFinished(
                ts=time.time(),
                session_id=session.session_id,
                name=session.name,
                cwd=session.cwd,
                stage=stage,
                report=report,
            )
        )

    def _check(self, session: ClaudeSession) -> tuple[bool, str, str]:
        sid = session.session_id
        flipped = session.status == "idle" and self._status.get(sid, "idle") != "idle"
        if not (flipped or self._transcript.turn_ended(session)):
            return (flipped, "", "")
        turn = self._transcript.jarvis_turn(session)
        if sid in self._watched and flipped:
            if turn is None or turn.owner_after or turn.report_id == self._stale.get(sid, ""):
                report = self._transcript.final_report(session)
                return (flipped, report, self._transcript.final_report_id(session))
        if turn is None or turn.report_id == self._stale.get(sid, ""):
            return (flipped, "", "")
        if not (turn.ended or flipped):
            return (flipped, "", "")
        return (flipped, turn.report, turn.report_id)

    def _drop(self, session_id: str) -> None:
        self._pids.pop(session_id, None)
        self._status.pop(session_id, None)
        self._stale.pop(session_id, None)
        self._armed.pop(session_id, None)
        self._replied.pop(session_id, None)
        self._grace.pop(session_id, None)
        self._watched.discard(session_id)

    def _watch(self) -> None:
        files = {f"{pid}.json" for pid in self._pids.values()}
        files |= {str(self._transcript.path(s)) for s in self._armed.values()}
        self._events.set_files(files)

    def _report(self, exc: SessionFormatError) -> None:
        if exc.reason != self._fault:
            self._fault = exc.reason
            logger.warning("Session bridge fault: {}", exc)
            self._bus.publish(SessionBridgeFault(ts=time.time(), reason=str(exc)))
