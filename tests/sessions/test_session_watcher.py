import asyncio
import json

from jarvis.contracts.events import SessionBridgeFault, SessionFinished
from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.jarvis_turn import JarvisTurn
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_watcher import SessionWatcher


class FakeBus:
    """Holds the published events."""

    """Collects published events."""

    def __init__(self):
        self.events = []

    def publish(self, event):
        """Holds one event."""
        """Stores the event."""
        self.events.append(event)


class FakeEvents:
    """Reports one change, then blocks."""

    def __init__(self):
        self.pending = 1
        self.started = False
        self.files = set()

    def start(self):
        """Marks the watch open."""
        self.started = True

    def stop(self):
        """Marks the watch closed."""
        self.started = False

    def set_files(self, names):
        """Records the watched names."""
        self.files = set(names)

    async def wait(self, timeout):
        """Returns once per pending change, then blocks."""
        if self.pending:
            self.pending -= 1
            return True
        await asyncio.Event().wait()


class FakeRegistry:
    """Lists one session with a settable status, or raises `error`."""

    """Holds one session whose status and error the test sets."""

    def __init__(self):
        self.status = "busy"
        self.error = None
        self.faults = []
        self.reads = 0
        self.gone = False

    async def list(self):
        """Returns the session."""
        if self.gone:
            return []
        """Lists the session."""
        self.reads += 1
        if self.error:
            raise self.error
        return [
            ClaudeSession(
                session_id="abc", name="s1", cwd="/w", status=self.status, waiting_for=None,
                pid=1, socket_path=None,
            )
        ]  # fmt: skip


def armed_session(status="busy"):
    return ClaudeSession(
        session_id="abc", name="s1", cwd="/w", status=status, waiting_for=None,
        pid=1, socket_path=None,
    )  # fmt: skip


def make_watcher(
    registry, transcript=None, events=None, bus=None, resync_s=1.0, arm=True, grace=0.0
):
    watcher = SessionWatcher(
        registry,
        transcript or FakeTranscript(),
        bus or FakeBus(),
        events or FakeEvents(),
        resync_s,
        grace,
    )
    if arm:
        watcher.arm(armed_session())
    return watcher


class FakeTranscript:
    """Returns a fixed report."""

    """Gives a fixed report."""

    report = "the report"
    turn_id = "u0"
    by_jarvis = True
    ended = False
    baseline = ""

    def path(self, session):
        """Returns the transcript path; the watch that follows an arm lands Jarvis's message."""
        self.landed = True
        return f"/p/{session.session_id}.jsonl"

    def turn_ended(self, session):
        """Tells whether the transcript's last turn ended."""
        return self.ended

    def holds_jarvis_message(self, session):
        """Tells whether the turn holds Jarvis's message."""
        return self.by_jarvis

    def final_report(self, session):
        """Returns the report."""
        """Returns the report."""
        return self.report

    def final_report_id(self, session):
        """Returns the id of the final entry."""
        return self.baseline if self.baseline and not self.ended else self.turn_id

    def jarvis_turn(self, session):
        """Returns the turn that holds Jarvis's message, or None."""
        if not self.by_jarvis:
            return None
        landed = getattr(self, "landed", False)
        return JarvisTurn(
            report=self.report,
            report_id=self.final_report_id(session) if landed else self.baseline,
            ended=self.ended,
            owner_after=False,
        )


async def test_busy_to_idle_publishes_one_finished_event_with_the_report():
    registry, bus = FakeRegistry(), FakeBus()
    watcher = make_watcher(registry, bus=bus)

    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert len(bus.events) == 1
    assert isinstance(bus.events[0], SessionFinished)
    assert bus.events[0].report == "the report"
    assert bus.events[0].name == "s1"


async def test_reply_then_done_publish_two_notices():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.baseline = "old"
    watcher = make_watcher(registry, transcript, bus=bus)

    transcript.ended = True
    await watcher.poll()
    await watcher.poll()
    transcript.report = "all done"
    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [
        ("reply", "the report"),
        ("done", "all done"),
    ]


async def test_a_reply_from_an_idle_session_publishes_one_notice():
    registry, bus = FakeRegistry(), FakeBus()
    watcher = make_watcher(registry, bus=bus)

    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert [e.stage for e in bus.events] == ["both"]


async def test_a_watched_owner_turn_publishes_one_notice_on_its_idle_flip():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.by_jarvis = False
    watcher = make_watcher(registry, transcript, bus=bus, arm=False)

    assert watcher.watch(armed_session()) is False
    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [("both", "the report")]


async def test_a_restart_between_the_stages_publishes_only_done():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.ended = True
    watcher = make_watcher(registry, transcript, bus=bus, arm=False)

    await watcher.arm_open_turns()
    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [("done", "")]


async def test_a_format_mismatch_publishes_one_fault_across_polls():
    registry, bus = FakeRegistry(), FakeBus()
    registry.faults = [SessionFormatError(__file__, "field peerProtocol: bad")]
    watcher = make_watcher(registry, bus=bus)

    await watcher.poll()
    await watcher.poll()

    assert len(bus.events) == 1
    assert isinstance(bus.events[0], SessionBridgeFault)
    assert "peerProtocol" in bus.events[0].reason


async def test_repeated_flips_publish_one_event_per_turn_and_an_empty_report_none():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    watcher = make_watcher(registry, transcript, bus=bus)

    async def flips(*statuses):
        for status in statuses:
            transcript.landed = False
            watcher.arm(armed_session(registry.status))
            registry.status = status
            await watcher.poll()

    transcript.report, transcript.turn_id = "", ""
    await flips("busy", "idle")
    assert bus.events == []

    transcript.report, transcript.turn_id = "PONG", "u1"
    await flips("busy", "idle", "busy", "idle", "busy", "idle")
    assert len(bus.events) == 1

    transcript.turn_id = "u2"
    await flips("busy", "idle")
    assert [e.report for e in bus.events] == ["PONG", "PONG"]


async def test_a_turn_the_owner_typed_publishes_nothing():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.by_jarvis = False
    watcher = make_watcher(registry, transcript, bus=bus)

    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()

    assert bus.events == []


async def test_a_change_notice_triggers_a_poll():
    registry, bus, events = FakeRegistry(), FakeBus(), FakeEvents()
    events.pending = 2
    watcher = make_watcher(registry, events=events, bus=bus, resync_s=60.0)
    polls = []
    real_poll = watcher.poll

    async def counted():
        polls.append(1)
        if len(polls) == 2:
            registry.status = "idle"
        await real_poll()

    watcher.poll = counted
    task = asyncio.create_task(watcher.run())
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert len(polls) == 3
    assert events.started is False


async def test_a_send_arms_the_session_file_and_its_finish_disarms_it():
    registry, bus, events = FakeRegistry(), FakeBus(), FakeEvents()
    watcher = make_watcher(registry, events=events, bus=bus)
    assert events.files == {"1.json", "/p/abc.jsonl"}

    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()

    assert len(bus.events) == 1
    assert events.files == set()


async def test_two_merged_messages_give_one_finish_and_disarm():
    registry, bus, events = FakeRegistry(), FakeBus(), FakeEvents()
    watcher = make_watcher(registry, events=events, bus=bus)
    watcher.arm(armed_session())

    for status in ("busy", "idle"):
        registry.status = status
        await watcher.poll()

    assert len(bus.events) == 1
    assert events.files == set()


async def test_with_nothing_armed_nothing_is_watched_or_read():
    registry, events = FakeRegistry(), FakeEvents()
    watcher = make_watcher(registry, events=events, arm=False)

    await watcher.poll()

    assert events.files == set()
    assert registry.reads == 0


async def test_startup_arms_a_busy_session_whose_turn_jarvis_opened():
    registry, events = FakeRegistry(), FakeEvents()
    watcher = make_watcher(registry, events=events, arm=False)

    await watcher.arm_open_turns()
    assert events.files == {"1.json", "/p/abc.jsonl"}

    registry.status = "idle"
    other = make_watcher(registry, events=FakeEvents(), arm=False)
    await other.arm_open_turns()
    assert other._events.files == set()


async def test_a_transcript_turn_end_while_the_status_stays_busy_publishes_once():
    registry, bus, events = FakeRegistry(), FakeBus(), FakeEvents()
    transcript = FakeTranscript()
    transcript.baseline = "old"
    watcher = make_watcher(registry, transcript, events=events, bus=bus)

    await watcher.poll()
    assert bus.events == []

    transcript.ended = True
    await watcher.poll()
    await watcher.poll()

    assert [e.stage for e in bus.events] == ["reply"]
    assert bus.events[0].report == "the report"
    assert events.files != set()

    registry.status = "idle"
    await watcher.poll()
    assert [e.stage for e in bus.events] == ["reply", "done"]
    assert events.files == set()


async def test_a_transcript_turn_end_of_an_owner_turn_stays_silent():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.by_jarvis, transcript.ended = False, True
    watcher = make_watcher(registry, transcript, bus=bus)

    await watcher.poll()

    assert bus.events == []


async def test_a_turn_end_followed_by_idle_within_the_grace_publishes_one_both_notice():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.baseline = "old"
    watcher = make_watcher(registry, transcript, bus=bus, grace=60.0)

    transcript.ended = True
    await watcher.poll()
    assert bus.events == []
    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert [e.stage for e in bus.events] == ["both"]


async def test_a_turn_end_still_busy_after_the_grace_publishes_a_reply():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.baseline = "old"
    watcher = make_watcher(registry, transcript, bus=bus, grace=0.01)

    transcript.ended = True
    await watcher.poll()
    await asyncio.sleep(0.02)
    await watcher.poll()

    assert [e.stage for e in bus.events] == ["reply"]


async def test_a_session_that_closes_after_its_reply_publishes_done_saying_so():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.baseline = "old"
    events = FakeEvents()
    watcher = make_watcher(registry, transcript, events=events, bus=bus)

    transcript.ended = True
    await watcher.poll()
    await watcher.poll()
    transcript.report = "last words"
    registry.gone = True
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [
        ("reply", "the report"),
        ("done", "The session closed. Its final text: last words"),
    ]
    assert events.files == set()


async def test_a_watched_session_that_closes_publishes_the_closing_notice():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.by_jarvis = False
    watcher = make_watcher(registry, transcript, bus=bus, arm=False)

    watcher.watch(armed_session())
    await watcher.poll()
    registry.gone = True
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [("done", "The session closed.")]


async def test_a_session_both_armed_and_watched_publishes_its_reply_and_its_idle_notice():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.baseline = "old"
    watcher = make_watcher(registry, transcript, bus=bus)

    watcher.watch(armed_session())
    transcript.ended = True
    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert [e.stage for e in bus.events] == ["reply", "done"]


async def test_a_watched_turn_that_ends_without_assistant_text_says_so():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    transcript.by_jarvis = False
    transcript.report = ""
    watcher = make_watcher(registry, transcript, bus=bus, arm=False)

    watcher.watch(armed_session())
    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [
        ("both", "The session finished without a reply.")
    ]


def _peer_line(sender, text):
    origin = {"kind": "peer", "from": sender}
    return {"type": "user", "origin": origin, "message": {"content": text}}


def _text_line(text, uuid):
    content = [{"type": "text", "text": text}]
    return {"type": "assistant", "uuid": uuid, "message": {"content": content}}


END = {"type": "system", "subtype": "turn_duration"}


async def test_an_agent_turn_right_after_jarvis_turn_still_publishes_jarvis_reply(tmp_path):
    from jarvis.sessions.session_transcript import SessionTranscript

    transcript = SessionTranscript(tmp_path)
    registry, bus = FakeRegistry(), FakeBus()
    session = armed_session()
    path = transcript.path(session)
    path.parent.mkdir(parents=True, exist_ok=True)

    def write(lines):
        path.write_text("\n".join(json.dumps(line) for line in lines) + "\n")

    earlier = [_peer_line("jarvis", "old"), _text_line("Old.", "a0"), END]
    write(earlier)
    watcher = make_watcher(registry, transcript, bus=bus, arm=False)
    watcher.arm(session)
    await watcher.poll()
    jarvis_turn = [_peer_line("jarvis", "five"), _text_line("Answers.", "a1"), END]
    agent_turn = [_peer_line("agent-7", "report"), _text_line("Agent.", "a2"), END]
    write(earlier + jarvis_turn + agent_turn)
    registry.status = "idle"
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [("both", "Answers.")]


async def test_a_watch_over_a_running_notification_turn_publishes_its_report_not_the_old_reply(
    tmp_path,
):
    from jarvis.sessions.session_transcript import SessionTranscript

    transcript = SessionTranscript(tmp_path)
    registry, bus = FakeRegistry(), FakeBus()
    session = armed_session()
    path = transcript.path(session)
    path.parent.mkdir(parents=True, exist_ok=True)

    def write(lines):
        path.write_text("\n".join(json.dumps(line) for line in lines) + "\n")

    jarvis_turn = [_peer_line("jarvis", "five"), _text_line("Old reply.", "a1"), END]
    write(jarvis_turn + [_peer_line("agent-7", "report")])
    watcher = make_watcher(registry, transcript, bus=bus, arm=False)
    assert watcher.watch(session) is False
    write(jarvis_turn + [_peer_line("agent-7", "report"), _text_line("Agent report.", "a2"), END])
    registry.status = "idle"
    await watcher.poll()

    assert [(e.stage, e.report) for e in bus.events] == [("both", "Agent report.")]
