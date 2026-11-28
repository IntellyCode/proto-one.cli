import json
from pathlib import Path

from jarvis.brain.confirmation import Confirmation
from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_index import SessionIndex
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

    def watch(self, session):
        """Records a watched session; a session is busy."""
        self.armed.append(session.session_id)
        return False


_TRANSCRIPT = SessionTranscript(Path("/nonexistent"))


async def _owner_asked():
    return True


def _make(registry, messenger, transcript=_TRANSCRIPT, asked=_owner_asked, confirm=None):
    async def confirmed(ts):
        return Confirmation(turn_id="T-2", refusal=None)

    return SessionTools(
        registry, messenger, FakeWatcher(), transcript, SessionIndex(Path("/nonexistent")),
        10, asked, confirm or confirmed, "Alex", 600.0,
    )  # fmt: skip


def _tool(tools, name):
    return next(t for t in tools.tools if t.name == name)


async def _call(tools, name, args=None):
    reply = await _tool(tools, name).handler(args or {})
    return reply["content"][0]["text"]


async def test_list_sessions_gives_one_line_per_session():
    tools = _make(FakeRegistry(), FakeMessenger())

    assert await _call(tools, "list_sessions") == "abc s1 (abc) idle in jarvis"


async def test_message_and_interrupt_send_through_the_messenger():
    messenger = FakeMessenger()
    tools = _make(FakeRegistry(), messenger)

    await _call(tools, "message_session", {"session_id": "s1", "text": "hi"})
    await _call(tools, "interrupt_session", {"session_id": "s1", "text": "stop"})

    assert messenger.calls == [("abc", "hi", False), ("abc", "stop", True)]


async def test_a_message_outside_the_owners_words_waits_for_his_yes():
    messenger = FakeMessenger()
    answers = [Confirmation(turn_id="T-3", refusal="Guest 1 said yes"), None]

    async def not_asked():
        return False

    async def confirm(ts):
        return answers.pop(0) or Confirmation(turn_id="T-4", refusal=None)

    tools = _make(FakeRegistry(), messenger, asked=not_asked, confirm=confirm)
    args = {"session_id": "s1", "text": "run the tests"}

    first = await _call(tools, "message_session", args)
    unclear = await _call(tools, "message_session", args)
    assert messenger.calls == []
    sent = await _call(tools, "message_session", args)

    assert "Read it back to him" in first
    assert unclear == "Alex's answer is unclear; the message waits."
    assert sent == "Sent."
    assert messenger.calls == [("abc", "run the tests", False)]


async def test_a_registry_fault_is_answered_as_a_line():
    tools = _make(FakeRegistry(SessionFormatError(__file__, "field x")), FakeMessenger())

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
    return _make(FakeRegistry(), FakeMessenger(), transcript)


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


async def test_a_message_sent_at_once_clears_the_waiting_message():
    messenger = FakeMessenger()
    flags = {"asked": False}

    async def asked():
        return flags["asked"]

    tools = _make(FakeRegistry(), messenger, asked=asked)
    args = {"session_id": "s1", "text": "deploy"}

    await _call(tools, "message_session", args)
    flags["asked"] = True
    await _call(tools, "message_session", args)
    flags["asked"] = False
    again = await _call(tools, "message_session", args)

    assert "Read it back to him" in again
    assert len(messenger.calls) == 1


async def test_sessions_recent_lists_entries_and_bounds_the_count(tmp_path: Path):
    projects = tmp_path / "p" / "-work-site"
    projects.mkdir(parents=True)
    for n in range(3):
        (projects / f"s{n}.jsonl").write_text(
            json.dumps(
                {"type": "ai-title", "aiTitle": f"T{n}", "cwd": "/work/site", "entrypoint": "cli"}
            )
            + "\n"
            + json.dumps({"type": "last-prompt", "lastPrompt": "p" * 400}) + "\n"
        )  # fmt: skip
    tools = _make(FakeRegistry(), FakeMessenger())
    tools._index = SessionIndex(tmp_path / "p")
    tools._read_max = 2

    reply = await _call(tools, "sessions_recent", {"folder": "/work/site", "count": 5})

    assert reply.count("folder: /work/site") == 2
    assert "last active: " in reply and "[clipped 100 more characters]" in reply
    assert "latest reply: \n" in reply + "\n"


async def test_sessions_recent_says_when_nothing_is_stored():
    tools = _make(FakeRegistry(), FakeMessenger())

    assert await _call(tools, "sessions_recent") == "No stored sessions found."
