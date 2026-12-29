import asyncio
import uuid
from pathlib import Path

import pytest

from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.tools import Act, Tool
from tests.sdk.live_mind import open_live_mind

TEXT = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
PROMPT = "When the person asks for a note, call the note tool once with the text 'hello'."
ASK = "Take a note that says hello."


async def open_session(tmp_path: Path, gate):
    """Opens a scratch responder session whose `note` tool sits behind the commit gate."""
    notes: list[dict] = []

    async def note(args: dict) -> dict:
        notes.append(args)
        return {"content": [{"type": "text", "text": "noted"}]}

    prompt = tmp_path / "prompt.md"
    prompt.write_text(PROMPT)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    session_id = str(uuid.uuid4())
    tools = [Tool("note", "Takes a note.", TEXT, Act.LOOK, note)]
    session = await open_live_mind(
        tmp_path, cwd, prompt, tools, session_id, model="haiku", gate=gate
    )
    return session, notes, cwd, session_id


@pytest.mark.sdk
async def test_a_tool_call_waits_at_the_gate_and_runs_once_the_verdict_is_true(tmp_path):
    reached, verdict = asyncio.Event(), asyncio.Event()

    async def gate(tool_use_id) -> bool:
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
    async def gate(tool_use_id) -> bool:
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
