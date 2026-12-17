import asyncio
import json
import uuid
from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool
from claude_agent_sdk._internal.sessions import _canonicalize_path, _find_project_dir

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_outcome import ToolOutcome
from tests.fakes import FakeRunSink

PROMPT = (
    "When the person asks for the slow task, call the slow tool once with the text 'one', wait "
    "for its result, call it once with the text 'two', then reply done."
)
SAY_PROMPT = (
    "When the person asks for the slow task, call the slow tool once with the text 'one', wait "
    "for its result, call the say tool once with the text 'Finished.', then reply done."
)
ASK = "Run the slow task."
MARKER = "[Request interrupted by user for tool use]"


class Scratch:
    """A scratch responder session with a `slow` tool behind a gate."""

    def __init__(self, tmp_path: Path, delays: dict[str, float], gate=None):
        self.tmp_path = tmp_path
        self.delays = delays
        self.gate = gate
        self.runs: list[str] = []
        self.started = asyncio.Event()
        self.cancelled = False
        self.session_id = str(uuid.uuid4())
        self.cwd = tmp_path / "cwd"
        self.cwd.mkdir()
        self.sessions: list = []
        self.prompt = PROMPT

    async def open(self, rewind: tuple[str, str] | None = None, session_id: str | None = None):
        """Opens a session, a fork of `rewind` when given."""
        config = JarvisConfig.load(Path("config/jarvis.yaml"))

        @tool("slow", "Runs a slow job.", {"text": str})
        async def slow(args: dict) -> dict:
            self.runs.append(args["text"])
            self.started.set()
            try:
                await asyncio.sleep(self.delays.get(args["text"], 0.0))
            except asyncio.CancelledError:
                self.cancelled = True
                raise
            return {"content": [{"type": "text", "text": f"slow done {args['text']}"}]}

        @tool("say", "Says a line aloud.", {"text": str})
        async def say(args: dict) -> dict:
            self.runs.append(f"say {args['text']}")
            return {"content": [{"type": "text", "text": "queued as S1"}]}

        prompt = self.tmp_path / "prompt.md"
        prompt.write_text(self.prompt)
        gateway = ClaudeGateway(
            config.claude, config.budget, FakeRunSink(), EventBus(asyncio.get_running_loop())
        )
        session = await gateway.open(
            "responder",
            "low",
            "live-interrupt",
            model="haiku",
            system_prompt=prompt,
            cwd=self.cwd,
            mcp=create_sdk_mcp_server("jarvis", tools=[slow, say]),
            mcp_tools=["slow", "say"],
            gate=self.gate,
            thinking="disabled",
            max_budget_usd=0.5,
            session_id=session_id or self.session_id,
            partial=True,
            replay=True,
            rewind=rewind,
        )
        self.sessions.append(session_id or self.session_id)
        return session

    def entries(self, session_id: str | None = None) -> list[dict]:
        """Returns the user and assistant entries of a session's transcript."""
        folder = _find_project_dir(_canonicalize_path(str(self.cwd)))
        path = None if folder is None else folder / f"{session_id or self.session_id}.jsonl"
        if path is None or not path.is_file():
            return []
        lines = [json.loads(line) for line in path.read_text().splitlines()]
        return [line for line in lines if line.get("type") in ("user", "assistant")]

    def clean(self):
        """Deletes every transcript the scratch opened."""
        for session_id in self.sessions:
            SessionFiles(self.cwd).delete(session_id)


def kinds(entry: dict) -> list[str]:
    content = entry["message"]["content"]
    return ["text"] if isinstance(content, str) else [block["type"] for block in content]


def results(entries: list[dict]) -> list[dict]:
    return [e for e in entries if e["type"] == "user" and "tool_result" in kinds(e)]


async def drain(session, prompt: str = ASK) -> list:
    return [message async for message in session.ask(prompt)]


@pytest.mark.sdk
async def test_an_interrupt_cancels_an_executing_tool_and_the_transcript_records_it(tmp_path):
    scratch = Scratch(tmp_path, {"one": 30.0})
    session = await scratch.open()
    try:
        asking = asyncio.create_task(drain(session))
        await asyncio.wait_for(scratch.started.wait(), 90)
        await session.interrupt()
        await asyncio.wait_for(asking, 30)
        await session.close()
        entries = scratch.entries()
    finally:
        scratch.clean()
    assert scratch.cancelled
    [rejected] = results(entries)
    assert "doesn't want to proceed" in json.dumps(rejected)
    assert MARKER in json.dumps(entries)


@pytest.mark.sdk
async def test_waiting_for_the_outcome_keeps_the_real_result_and_the_point_follows_it(tmp_path):
    scratch = Scratch(tmp_path, {"one": 0.5, "two": 30.0})
    session = await scratch.open()
    answered = asyncio.Event()
    text: list[str] = []

    async def read():
        async for message in session.ask(ASK):
            if isinstance(message, ToolOutcome):
                answered.set()
            if isinstance(message, TextDelta):
                text.append(message.text)

    try:
        asking = asyncio.create_task(read())
        await asyncio.wait_for(answered.wait(), 90)
        await session.interrupt()
        await asyncio.wait_for(asking, 30)
        point = session.point
        await session.close()
        entries = scratch.entries()
        first = results(entries)[0]
        assert "slow done one" in json.dumps(first)
        assert point == (scratch.session_id, first["uuid"])
        fork = await scratch.open(rewind=point, session_id=str(uuid.uuid4()))
        try:
            asked = await drain(
                fork,
                "In one sentence: what did the slow tool return for 'one'? Call no tool.",
            )
        finally:
            await fork.close()
    finally:
        scratch.clean()
    assert "done one" in "".join(m.text for m in asked if isinstance(m, TextDelta))


@pytest.mark.sdk
async def test_a_call_held_at_the_gate_is_cancelled_by_the_interrupt_and_never_runs(tmp_path):
    reached = asyncio.Event()

    async def gate() -> bool:
        reached.set()
        await asyncio.Event().wait()
        return True

    scratch = Scratch(tmp_path, {}, gate)
    session = await scratch.open()
    try:
        asking = asyncio.create_task(drain(session))
        await asyncio.wait_for(reached.wait(), 90)
        await session.interrupt()
        await asyncio.wait_for(asking, 30)
        await session.close()
        entries = scratch.entries()
    finally:
        scratch.clean()
    assert scratch.runs == []
    assert MARKER in json.dumps(entries)


@pytest.mark.sdk
async def test_the_prompt_echo_carries_the_transcripts_prompt_uuid_and_keep_prompt_takes_it(
    tmp_path,
):
    reached = asyncio.Event()

    async def gate() -> bool:
        reached.set()
        await asyncio.Event().wait()
        return True

    scratch = Scratch(tmp_path, {}, gate)
    session = await scratch.open()
    try:
        asking = asyncio.create_task(drain(session))
        await asyncio.wait_for(reached.wait(), 90)
        assert session.point is None
        session.keep_prompt()
        point = session.point
        await session.interrupt()
        await asyncio.wait_for(asking, 30)
        await session.close()
        entries = scratch.entries()
    finally:
        scratch.clean()
    [prompt] = [e for e in entries if e["type"] == "user" and kinds(e) == ["text"]][:1]
    assert prompt["message"]["content"] == ASK
    assert point == (scratch.session_id, prompt["uuid"])


@pytest.mark.sdk
async def test_a_fork_before_an_answered_call_removes_it_and_keeps_the_earlier_result(tmp_path):
    scratch = Scratch(tmp_path, {"one": 0.0})
    scratch.prompt = SAY_PROMPT
    session = await scratch.open()
    try:
        await drain(session)
        steps = list(session.steps)
        await session.close()
        assert scratch.runs == ["one", "say Finished."]
        entries = scratch.entries()
        slow_result = results(entries)[0]
        before_say = next(step for step in steps if len(step.tool_use_ids) == 1)
        assert before_say.point == (scratch.session_id, slow_result["uuid"])
        fork = await scratch.open(rewind=before_say.point, session_id=str(uuid.uuid4()))
        fork_id = scratch.sessions[-1]
        try:
            asked = await drain(fork, "In one sentence: what did the slow tool return? No tools.")
        finally:
            await fork.close()
        kept = json.dumps(scratch.entries(fork_id))
    finally:
        scratch.clean()
    assert "slow done one" in kept
    assert "mcp__jarvis__say" not in kept and "queued as S1" not in kept
    assert "done one" in "".join(m.text for m in asked if isinstance(m, TextDelta))
