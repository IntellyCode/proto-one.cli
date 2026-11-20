from jarvis.contracts.events import SessionBridgeFault, SessionFinished
from jarvis.contracts.records import ClaudeSession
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


class FakeRegistry:
    """Lists one session with a settable status, or raises `error`."""

    """Holds one session whose status and error the test sets."""

    def __init__(self):
        self.status = "busy"
        self.error = None

    async def list(self):
        """Returns the session."""
        """Lists the session."""
        if self.error:
            raise self.error
        return [
            ClaudeSession(
                session_id="abc", name="s1", cwd="/w", status=self.status, waiting_for=None,
                pid=1, socket_path=None,
            )
        ]  # fmt: skip


class FakeTranscript:
    """Returns a fixed report."""

    """Gives a fixed report."""

    report = "the report"
    turn_id = "u0"
    by_jarvis = True

    def started_by_jarvis(self, session):
        """Tells whether Jarvis opened the turn."""
        return self.by_jarvis

    def final_report(self, session):
        """Returns the report."""
        """Returns the report."""
        return self.report

    def final_report_id(self, session):
        """Returns the id of the final entry."""
        return self.turn_id


async def test_busy_to_idle_publishes_one_finished_event_with_the_report():
    registry, bus = FakeRegistry(), FakeBus()
    watcher = SessionWatcher(registry, FakeTranscript(), bus, 1.0)

    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert len(bus.events) == 1
    assert isinstance(bus.events[0], SessionFinished)
    assert bus.events[0].report == "the report"
    assert bus.events[0].name == "s1"


async def test_a_format_mismatch_publishes_one_fault_across_polls():
    registry, bus = FakeRegistry(), FakeBus()
    registry.error = SessionFormatError(__file__, "field peerProtocol: bad")
    watcher = SessionWatcher(registry, FakeTranscript(), bus, 1.0)

    await watcher.poll()
    await watcher.poll()

    assert len(bus.events) == 1
    assert isinstance(bus.events[0], SessionBridgeFault)
    assert "peerProtocol" in bus.events[0].reason


async def test_repeated_flips_publish_one_event_per_turn_and_an_empty_report_none():
    registry, bus, transcript = FakeRegistry(), FakeBus(), FakeTranscript()
    watcher = SessionWatcher(registry, transcript, bus, 1.0)

    async def flips(*statuses):
        for status in statuses:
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
    watcher = SessionWatcher(registry, transcript, bus, 1.0)

    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()

    assert bus.events == []
