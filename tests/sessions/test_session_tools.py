from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_tools import SessionTools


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


def _tool(tools, name):
    return next(t for t in tools.tools if t.name == name)


async def _call(tools, name, args=None):
    reply = await _tool(tools, name).handler(args or {})
    return reply["content"][0]["text"]


async def test_list_sessions_gives_one_line_per_session():
    tools = SessionTools(FakeRegistry(), FakeMessenger(), FakeWatcher())

    assert await _call(tools, "list_sessions") == "abc s1 (abc) idle in jarvis"


async def test_message_and_interrupt_send_through_the_messenger():
    messenger = FakeMessenger()
    tools = SessionTools(FakeRegistry(), messenger, FakeWatcher())

    await _call(tools, "message_session", {"session_id": "s1", "text": "hi"})
    await _call(tools, "interrupt_session", {"session_id": "s1", "text": "stop"})

    assert messenger.calls == [("abc", "hi", False), ("abc", "stop", True)]


async def test_a_registry_fault_is_answered_as_a_line():
    tools = SessionTools(
        FakeRegistry(SessionFormatError(__file__, "field x")), FakeMessenger(), FakeWatcher()
    )

    assert "needs an update" in await _call(tools, "list_sessions")
