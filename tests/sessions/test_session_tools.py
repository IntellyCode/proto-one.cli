import json
from pathlib import Path

from jarvis.contracts.records import ClaudeSession
from jarvis.sessions.session_format_error import SessionFormatError
from jarvis.sessions.session_index import SessionIndex
from jarvis.sessions.session_tools import SessionTools
from jarvis.sessions.session_transcript import SessionTranscript
from tests.fakes.served import served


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
    """Records the watches."""

    def __init__(self):
        """Starts with no watches."""
        self.watches = []

    def watch(self, session, until):
        """Records one watch; a session is busy."""
        self.watches.append((session.session_id, until))
        return False


_TRANSCRIPT = SessionTranscript(Path("/nonexistent"))


def _make(registry, messenger, transcript=_TRANSCRIPT, watcher=None):
    return SessionTools(
        registry, messenger, watcher or FakeWatcher(), transcript,
        SessionIndex(Path("/nonexistent")), 10,
    )  # fmt: skip


def _tool(tools, name):
    return next(t for t in served(tools.tools) if t.name == name)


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


async def test_a_message_sends_and_arms_nothing():
    messenger, watcher = FakeMessenger(), FakeWatcher()
    tools = _make(FakeRegistry(), messenger, watcher=watcher)

    reply = await _call(tools, "message_session", {"session_id": "s1", "text": "run the tests"})
    await _call(tools, "interrupt_session", {"session_id": "s1", "text": "stop"})

    assert reply == "Sent."
    assert messenger.calls == [("abc", "run the tests", False), ("abc", "stop", True)]
    assert watcher.watches == []


async def test_an_unreachable_session_answers_unreachable():
    class Broken(FakeMessenger):
        async def send(self, session, text, interrupt):
            raise OSError("socket closed")

    tools = _make(FakeRegistry(), Broken())

    reply = await _call(tools, "message_session", {"session_id": "s1", "text": "hi"})

    assert reply == "The session is unreachable, it has probably ended (socket closed)."


async def test_watch_session_hands_its_mode_to_the_watcher():
    watcher = FakeWatcher()
    tools = _make(FakeRegistry(), FakeMessenger(), watcher=watcher)

    reply = await _call(tools, "watch_session", {"session_id": "s1", "until": "idle"})

    assert watcher.watches == [("abc", "idle")]
    assert reply == "Watching s1; its idle reaches you as a session notice."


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
