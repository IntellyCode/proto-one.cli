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

    def final_report(self, session):
        """Returns the report."""
        """Returns the report."""
        return "the report"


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
