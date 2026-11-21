import json
from pathlib import Path

from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_tools import SessionTools
from jarvis.sessions.session_transcript import SessionTranscript


class FakeRegistry:
    """Answers with one session, or raises `error`."""

    """Holds one session, or raises `error`."""

    def __init__(self, error=None):
        """Takes the error to raise."""
        self.error = error

    async def list(self):
        """Returns the one session."""
        """Lists the session."""
        if self.error:
            raise self.error
        return [await self.find("abc")]

    async def find(self, ref):
        """Returns the one session."""
        """Finds the session."""
        if self.error:
            raise self.error
        return ClaudeSession(
            session_id="abc", name="s1", cwd="/work/jarvis", status="idle", waiting_for=None,
            pid=1, socket_path=None,
        )  # fmt: skip


class FakeMessenger:
    """Records the sends."""

    """Records the sends."""

    def __init__(self):
        """Starts with no calls."""
        self.calls = []

    async def send(self, session, text, interrupt):
        """Records one send."""
        """Records one send."""
        self.calls.append((session.session_id, text, interrupt))
        return "Sent."


class FakeWatcher:
    """Records armed and released sessions."""

    def __init__(self):
        """Starts with no armed sessions."""
        self.armed = []
        self.released = []

    def arm(self, session):
        """Records an armed session."""
        self.armed.append(session.session_id)

    def unarm(self, session_id):
        """Records a released session."""
        self.released.append(session_id)


_TRANSCRIPT = SessionTranscript(Path("/nonexistent"))


def _tool(tools, name):
    return next(t for t in tools.tools if t.name == name)


async def _call(tools, name, args=None):
    reply = await _tool(tools, name).handler(args or {})
    return reply["content"][0]["text"]


async def test_list_sessions_gives_one_line_per_session():
    tools = SessionTools(FakeRegistry(), FakeMessenger(), FakeWatcher(), _TRANSCRIPT, 10)

    assert await _call(tools, "list_sessions") == "abc s1 (abc) idle in jarvis"


async def test_message_and_interrupt_send_through_the_messenger():
    messenger = FakeMessenger()
    tools = SessionTools(FakeRegistry(), messenger, FakeWatcher(), _TRANSCRIPT, 10)

    await _call(tools, "message_session", {"session_id": "s1", "text": "hi"})
    await _call(tools, "interrupt_session", {"session_id": "s1", "text": "stop"})

    assert messenger.calls == [("abc", "hi", False), ("abc", "stop", True)]


async def test_a_registry_fault_is_answered_as_a_line():
    tools = SessionTools(
        FakeRegistry(SessionFormatError(__file__, "field x")),
        FakeMessenger(),
        FakeWatcher(),
        _TRANSCRIPT,
        10,
    )

    assert "needs an update" in await _call(tools, "list_sessions")


def _transcript_tools(tmp_path):
    transcript = SessionTranscript(tmp_path)
    session = ClaudeSession(
        session_id="abc", name="s1", cwd="/work/jarvis", status="idle", waiting_for=None,
        pid=1, socket_path=None,
    )  # fmt: skip
    path = transcript.path(session)
    path.parent.mkdir(parents=True)
    reply = lambda t: {"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}}  # noqa: E731
    lines = [
        {"type": "user", "message": {"content": "question"}},
        reply("first answer"),
        {
            "type": "user",
            "origin": {"kind": "peer", "from": "jarvis"},
            "message": {"content": "ping"},
        },
        reply("final answer"),
    ]
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
    return SessionTools(FakeRegistry(), FakeMessenger(), FakeWatcher(), transcript, 10)


async def test_read_session_returns_the_final_assistant_text(tmp_path):
    tools = _transcript_tools(tmp_path)

    assert await _call(tools, "read_session", {"session_id": "s1"}) == "final answer"


async def test_read_session_count_returns_labelled_messages_oldest_first(tmp_path):
    tools = _transcript_tools(tmp_path)

    reply = await _call(tools, "read_session", {"session_id": "s1", "count": 3})

    assert reply.endswith("[assistant] first answer\n\n[jarvis] ping\n\n[assistant] final answer")
    assert reply.startswith("Messages 1–3 of the main thread, counted from the end.")


async def test_read_session_offset_skips_the_newest_messages(tmp_path):
    tools = _transcript_tools(tmp_path)

    reply = await _call(tools, "read_session", {"session_id": "s1", "offset": 1})

    assert reply.startswith("Messages 2–2 of the main thread, counted from the end.")
    assert reply.endswith("[jarvis] ping")


async def test_read_session_from_start_reads_forward(tmp_path):
    tools = _transcript_tools(tmp_path)

    reply = await _call(
        tools, "read_session", {"session_id": "s1", "from_start": True, "offset": 1, "count": 2}
    )

    assert reply.startswith("Messages 2–3 of the main thread, counted from the start.")
    assert reply.endswith("[assistant] first answer\n\n[jarvis] ping")
