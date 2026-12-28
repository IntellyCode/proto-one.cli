import asyncio
import json
import shutil
import tempfile
import time
from pathlib import Path

import pytest

from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_messenger import SessionMessenger


class FakeRegistry:
    """Answers `find` with a session whose status steps through `statuses`."""

    """Answers every lookup with the next scripted status."""

    def __init__(self, statuses, updated_at=None):
        self.statuses = list(statuses)
        self.updated_at = updated_at

    async def find(self, ref):
        """Returns the session with the next status."""
        """Returns the session with the next status."""
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return ClaudeSession(
            session_id=ref, name="s1", cwd="/w", status=status, waiting_for=None, pid=1,
            socket_path=None, status_updated_at=self.updated_at,
        )  # fmt: skip


@pytest.fixture
def tmp_path():
    """A short directory; Unix socket paths have a length limit."""
    path = Path(tempfile.mkdtemp(dir="/tmp"))
    yield path
    shutil.rmtree(path)


async def _serve(path, lines):
    async def handle(reader, writer):
        lines.append(json.loads(await reader.readline()))
        writer.close()

    return await asyncio.start_unix_server(handle, path=str(path))


def _session(socket_path, status):
    return ClaudeSession(
        session_id="abc", name="s1", cwd="/w", status=status, waiting_for=None, pid=1,
        socket_path=str(socket_path),
    )  # fmt: skip


async def test_a_message_writes_the_line_and_reports_the_turn_started(tmp_path):
    lines: list[dict] = []
    server = await _serve(tmp_path / "s.sock", lines)
    messenger = SessionMessenger(FakeRegistry(["busy"]), "Alex", 0.5)

    reply = await messenger.send(_session(tmp_path / "s.sock", "idle"), "say OK", False)
    server.close()
    await server.wait_closed()

    assert lines == [
        {
            "type": "user",
            "from": "jarvis",
            "message": {"role": "user", "content": "Message from Jarvis, for Alex:\nsay OK"},
        }
    ]
    assert "turn has started" in reply


async def test_an_idle_session_that_stays_idle_holds_the_message_for_approval(tmp_path):
    server = await _serve(tmp_path / "s.sock", [])
    messenger = SessionMessenger(FakeRegistry(["idle"]), "Alex", 0.05)

    reply = await messenger.send(_session(tmp_path / "s.sock", "idle"), "x", False)
    server.close()

    assert "waits for the owner's approval" in reply
    assert "bypass-permissions" in reply


async def test_a_fast_turn_back_at_idle_with_an_advanced_timestamp_reports_started(tmp_path):
    server = await _serve(tmp_path / "s.sock", [])
    messenger = SessionMessenger(FakeRegistry(["idle"], updated_at=2000), "Alex", 0.5)
    session = _session(tmp_path / "s.sock", "idle").model_copy(update={"status_updated_at": 1000})

    reply = await messenger.send(session, "x", False)
    server.close()

    assert "turn has started" in reply


async def test_a_message_to_a_busy_session_is_queued(tmp_path):
    server = await _serve(tmp_path / "s.sock", [])
    messenger = SessionMessenger(FakeRegistry(["busy"]), "Alex", 0.05)

    reply = await messenger.send(_session(tmp_path / "s.sock", "busy"), "x", False)
    server.close()

    assert "queued" in reply


async def test_an_interrupt_carries_priority_now_and_reports_the_status_leaving_busy(tmp_path):
    lines: list[dict] = []
    server = await _serve(tmp_path / "s.sock", lines)
    messenger = SessionMessenger(FakeRegistry(["busy", "idle"]), "Alex", 0.5)

    reply = await messenger.send(_session(tmp_path / "s.sock", "busy"), "stop", True)
    server.close()

    assert lines[0]["priority"] == "now"
    assert "interrupted" in reply


async def test_an_interrupt_of_a_session_that_stays_busy_says_so(tmp_path):
    server = await _serve(tmp_path / "s.sock", [])
    messenger = SessionMessenger(FakeRegistry(["busy"]), "Alex", 0.05)

    reply = await messenger.send(_session(tmp_path / "s.sock", "busy"), "stop", True)
    server.close()

    assert "still busy" in reply


async def test_an_absent_socket_raises_an_os_error(tmp_path):
    messenger = SessionMessenger(FakeRegistry(["idle"]), "Alex", 0.05)

    with pytest.raises(OSError):
        await messenger.send(_session(tmp_path / "none.sock", "idle"), "x", False)


async def test_an_interrupt_of_an_idle_session_says_the_session_was_idle(tmp_path):
    server = await _serve(tmp_path / "s.sock", [])
    messenger = SessionMessenger(FakeRegistry(["idle"]), "Alex", 0.05)

    reply = await messenger.send(_session(tmp_path / "s.sock", "idle"), "stop", True)
    server.close()

    assert "was idle" in reply
    assert "interrupted" not in reply


async def test_a_session_that_closes_after_the_write_reports_the_message_sent(tmp_path):
    class Closing:
        async def find(self, ref):
            raise LookupError("gone")

    server = await _serve(tmp_path / "s.sock", [])
    messenger = SessionMessenger(Closing(), "Alex", 0.5)

    reply = await messenger.send(_session(tmp_path / "s.sock", "idle"), "x", False)
    server.close()

    assert reply.startswith("Sent.")
    assert "closed" in reply


async def test_a_message_to_an_idle_session_reports_the_turn_started_at_once(tmp_path):
    lines: list[dict] = []
    server = await _serve(tmp_path / "s.sock", lines)
    messenger = SessionMessenger(FakeRegistry(["busy"]), "Alex", 3.0)

    started = time.monotonic()
    reply = await messenger.send(_session(tmp_path / "s.sock", "idle"), "say OK", False)
    elapsed = time.monotonic() - started
    server.close()

    assert elapsed < 1.0
    assert "turn has started" in reply


async def test_an_interrupt_of_a_busy_session_returns_once_the_turn_ends(tmp_path):
    lines: list[dict] = []
    server = await _serve(tmp_path / "s.sock", lines)
    messenger = SessionMessenger(FakeRegistry(["idle"]), "Alex", 3.0)

    started = time.monotonic()
    reply = await messenger.send(_session(tmp_path / "s.sock", "busy"), "stop", True)
    elapsed = time.monotonic() - started
    server.close()

    assert elapsed < 1.0
    assert "was interrupted" in reply
