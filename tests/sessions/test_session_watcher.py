import asyncio
from pathlib import Path

import pytest

from jarvis.contracts.events import Notice
from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_watcher import NO_REPLY, SessionWatcher
from tests.turns.fakes import drain


class FakeBus:
    """Collects published events."""

    def __init__(self):
        self.events = []
        self.published = asyncio.Event()

    def publish(self, event):
        """Stores the event."""
        self.events.append(event)
        self.published.set()


class FakeRegistry:
    """Lists one session with a settable status, or raises `error`."""

    def __init__(self, folder=Path("/r")):
        self.folder = folder
        self.status = "busy"
        self.error = None
        self.faults = []
        self.gone = False

    def path(self, session):
        """Returns the registry entry file."""
        return self.folder / f"{session.pid}.json"

    async def list(self):
        """Returns the session."""
        if self.error:
            raise self.error
        return [] if self.gone else [session(self.status)]


class FakeTranscript:
    """Holds the latest report and its id."""

    def __init__(self, folder=Path("/p")):
        self.folder = folder
        self.report = "old"
        self.report_id = "u0"

    def path(self, session):
        """Returns the transcript path."""
        return self.folder / f"{session.session_id}.jsonl"

    def final_report(self, session):
        """Returns the report."""
        return self.report

    def final_report_id(self, session):
        """Returns the id of the final entry."""
        return self.report_id

    def reply(self, text, report_id):
        """Appends a new reply."""
        self.report, self.report_id = text, report_id


def session(status="busy"):
    return ClaudeSession(
        session_id="abc", name="s1", cwd="/w", status=status, waiting_for=None,
        pid=1, socket_path=None,
    )  # fmt: skip


def make(registry=None, transcript=None):
    registry, transcript = registry or FakeRegistry(), transcript or FakeTranscript()
    bus = FakeBus()
    watcher = SessionWatcher(registry, transcript, bus, 1.0)
    return watcher, registry, transcript, bus


async def test_a_reply_watch_fires_on_the_next_reply_text_while_busy():
    watcher, registry, transcript, bus = make()
    watcher.watch(session(), "reply")

    await watcher.poll()
    assert bus.events == []
    transcript.reply("new text", "u1")
    await watcher.poll()

    assert [e.text for e in bus.events] == ["[Session s1]: replied: new text"]


async def test_a_reply_watch_fires_on_a_reply_from_an_idle_session():
    registry = FakeRegistry()
    registry.status = "idle"
    watcher, _, transcript, bus = make(registry)
    watcher.watch(session("idle"), "reply")

    await watcher.poll()
    assert bus.events == []
    transcript.reply("new text", "u1")
    await watcher.poll()

    assert [e.text for e in bus.events] == [
        "[Session s1]: replied and finished all its work: new text"
    ]


async def test_a_reply_watch_ignores_the_reply_on_record():
    watcher, registry, transcript, bus = make()
    watcher.watch(session(), "reply")

    registry.status = "idle"
    await watcher.poll()
    await watcher.poll()

    assert bus.events == []


async def test_an_idle_watch_fires_on_the_busy_to_idle_flip_with_the_latest_report():
    watcher, registry, transcript, bus = make()
    assert watcher.watch(session(), "idle") is False

    await watcher.poll()
    transcript.reply("mid-turn text", "u1")
    await watcher.poll()
    assert bus.events == []
    transcript.reply("final text", "u2")
    registry.status = "idle"
    await watcher.poll()

    assert [e.text for e in bus.events] == [
        "[Session s1]: replied and finished all its work: final text"
    ]


async def test_an_idle_watch_on_an_idle_session_publishes_at_once():
    watcher, _, transcript, bus = make()

    assert watcher.watch(session("idle"), "idle") is True

    assert [e.text for e in bus.events] == ["[Session s1]: replied and finished all its work: old"]


async def test_an_idle_flip_without_text_publishes_no_reply():
    watcher, registry, transcript, bus = make()
    transcript.reply("", "")
    watcher.watch(session(), "idle")

    registry.status = "idle"
    await watcher.poll()

    assert [e.text.split(": ", 2)[2] for e in bus.events] == [NO_REPLY]


async def test_an_idle_flip_after_a_silent_turn_publishes_the_reply_since_the_watch_started():
    watcher, registry, transcript, bus = make()
    watcher.watch(session(), "idle")
    transcript.reply("the answer", "u1")

    registry.status = "idle"
    await watcher.poll()

    assert [e.text.split(": ", 2)[2] for e in bus.events] == ["the answer"]


async def test_an_idle_flip_with_only_the_reply_on_record_publishes_no_reply():
    watcher, registry, _, bus = make()
    watcher.watch(session(), "idle")

    registry.status = "idle"
    await watcher.poll()

    assert [e.text.split(": ", 2)[2] for e in bus.events] == [NO_REPLY]


async def test_a_second_watch_replaces_the_first():
    watcher, registry, transcript, bus = make()
    watcher.watch(session(), "idle")
    watcher.watch(session(), "reply")

    transcript.reply("new text", "u1")
    await watcher.poll()
    registry.status = "idle"
    await watcher.poll()

    assert [e.text for e in bus.events] == ["[Session s1]: replied: new text"]


async def test_a_watch_fires_once():
    watcher, registry, transcript, bus = make()
    watcher.watch(session(), "reply")

    transcript.reply("one", "u1")
    await watcher.poll()
    transcript.reply("two", "u2")
    await watcher.poll()
    await watcher.poll()

    assert [e.text.split(": ", 2)[2] for e in bus.events] == ["one"]


async def test_a_closed_session_publishes_a_done_notice():
    watcher, registry, transcript, bus = make()
    watcher.watch(session(), "reply")

    registry.gone = True
    await watcher.poll()
    await watcher.poll()

    assert [e.text for e in bus.events] == [
        "[Session s1]: finished all its work: The session closed."
    ]


async def test_a_watched_session_that_finishes_is_told_within_a_second(tmp_path):
    registry, transcript = FakeRegistry(tmp_path), FakeTranscript(tmp_path)
    bus = FakeBus()
    watcher = SessionWatcher(registry, transcript, bus, 60.0)
    entry = registry.path(session())
    entry.write_text("busy")
    watcher.watch(session(), "idle")
    running = asyncio.create_task(watcher.run())
    try:
        await drain()
        transcript.reply("final text", "u1")
        registry.status = "idle"
        entry.write_text("idle now")
        async with asyncio.timeout(1.0):
            await bus.published.wait()
    finally:
        running.cancel()

    assert [e.text for e in bus.events] == [
        "[Session s1]: replied and finished all its work: final text"
    ]


async def test_a_format_fault_publishes_once_per_reason():
    watcher, registry, _, bus = make()
    watcher.watch(session(), "reply")
    registry.error = SessionFormatError(__file__, "field x")

    await watcher.poll()
    await watcher.poll()

    [fault] = [e for e in bus.events if isinstance(e, Notice)]
    assert fault.text.startswith("[Status]: The session bridge needs an update: ")


@pytest.mark.parametrize("until", ["reply", "idle"])
async def test_a_watch_added_or_replaced_during_a_poll_leaves_the_watcher_running(until):
    watcher, _, transcript, bus = make()
    watcher.watch(session("busy"), "reply")
    read, added = transcript.final_report, []

    def read_while_he_watches(found):
        if not added:
            added.append(True)
            watcher.watch(session("idle" if until == "idle" else "busy"), until)
        return read(found)

    transcript.final_report = read_while_he_watches
    await watcher.poll()
    transcript.reply("new text", "u1")
    await watcher.poll()

    assert not any("closed" in e.text for e in bus.events)


async def test_a_session_watched_during_a_poll_is_not_told_closed():
    watcher, registry, _, bus = make()
    watcher.watch(session("busy"), "reply")
    real = registry.list
    other = session("busy").model_copy(update={"session_id": "def", "pid": 2})

    async def list_then_watch():
        found = await real()
        watcher.watch(other, "reply")
        return found

    registry.list = list_then_watch
    await watcher.poll()

    assert bus.events == []
