import asyncio
import uuid
from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.tool_outcome import ToolOutcome
from tests.fakes import FakeRunSink

PROMPT = "When the person asks for a note, call the note tool once with the text 'hello'."
ASK = "Take a note that says hello."


async def open_session(tmp_path: Path, gate):
    """Opens a scratch responder session whose `note` tool sits behind the commit gate."""
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    notes: list[dict] = []

    @tool("note", "Takes a note.", {"text": str})
    async def note(args: dict) -> dict:
        notes.append(args)
        return {"content": [{"type": "text", "text": "noted"}]}

    prompt = tmp_path / "prompt.md"
    prompt.write_text(PROMPT)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    session_id = str(uuid.uuid4())
    gateway = ClaudeGateway(
        config.claude, config.budget, FakeRunSink(), EventBus(asyncio.get_running_loop())
    )
    session = await gateway.open(
        "responder",
        "low",
        "live-gate",
        model="haiku",
        system_prompt=prompt,
        cwd=cwd,
        mcp=create_sdk_mcp_server("jarvis", tools=[note]),
        mcp_tools=["note"],
        gate=gate,
        thinking="disabled",
        max_budget_usd=0.5,
        session_id=session_id,
    )
    return session, notes, cwd, session_id


@pytest.mark.sdk
async def test_a_tool_call_waits_at_the_gate_and_runs_once_the_verdict_is_true(tmp_path):
    reached, verdict = asyncio.Event(), asyncio.Event()

    async def gate() -> bool:
        reached.set()
        await verdict.wait()
        return True

    session, notes, cwd, session_id = await open_session(tmp_path, gate)
    try:
        asking = asyncio.create_task(_collect(session))
        await asyncio.wait_for(reached.wait(), 90)
        await asyncio.sleep(2)
        assert notes == [] and not asking.done()
        verdict.set()
        await asyncio.wait_for(asking, 90)
    finally:
        await session.close()
        SessionFiles(cwd).delete(session_id)
    assert notes == [{"text": "hello"}]


@pytest.mark.sdk
async def test_a_false_verdict_denies_the_call_and_the_tool_never_runs(tmp_path):
    async def gate() -> bool:
        return False

    session, notes, cwd, session_id = await open_session(tmp_path, gate)
    try:
        messages = await asyncio.wait_for(_collect(session), 90)
    finally:
        await session.close()
        SessionFiles(cwd).delete(session_id)
    assert notes == []
    outcomes = [m for m in messages if isinstance(m, ToolOutcome)]
    assert outcomes and "The owner kept talking; this turn was replaced." in outcomes[0].text


async def _collect(session) -> list:
    return [message async for message in session.ask(ASK)]
