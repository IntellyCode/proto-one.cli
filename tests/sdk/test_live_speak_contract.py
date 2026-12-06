import asyncio
import json
import uuid
from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool
from claude_agent_sdk._internal.sessions import _canonicalize_path, _find_project_dir

from jarvis.brain.speak_stream import SpeakStream
from jarvis.brain.speech_line import SpeechLine
from jarvis.brain.speech_notice import SpeechNotice
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_input_delta import ToolInputDelta
from jarvis.sdk.tool_started import ToolStarted
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner

PROMPT = (
    "You speak to Alex only by calling the speak tool, one paragraph of at least three sentences "
    "per call. Text outside the tool is silent. A notification block about a speech id tells you "
    "what happened to that line; answer questions about it in plain text outside the tool."
)
ASK = "Alex says: tell me about the sea, in one speak call."


async def open_session(tmp_path: Path, model: str | None, system: str = PROMPT):
    """Opens a scratch responder session with an in-process `speak` tool."""
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    calls: list[dict] = []

    @tool("speak", "Says one paragraph aloud.", {"text": str})
    async def speak(args: dict) -> dict:
        calls.append(args)
        return {"content": [{"type": "text", "text": f"queued as S{len(calls)}"}]}

    prompt = tmp_path / "prompt.md"
    prompt.write_text(system)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    session_id = str(uuid.uuid4())
    gateway = ClaudeGateway(
        config.claude, config.budget, FakeRunSink(), EventBus(asyncio.get_running_loop())
    )
    session = await gateway.open(
        "responder",
        "low",
        "live-speak",
        model=model,
        system_prompt=prompt,
        cwd=cwd,
        mcp=create_sdk_mcp_server("jarvis", tools=[speak]),
        mcp_tools=["speak"],
        partial=True,
        thinking="disabled",
        replay=True,
        max_budget_usd=0.5,
        session_id=session_id,
    )
    return session, calls, cwd, session_id


def entries(cwd: Path, session_id: str) -> list[dict]:
    folder = _find_project_dir(_canonicalize_path(str(cwd)))
    assert folder is not None, "the CLI wrote no project folder"
    path = folder / f"{session_id}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@pytest.mark.sdk
async def test_a_speak_call_streams_its_input_before_it_completes_and_decodes_whole(tmp_path):
    session, calls, cwd, session_id = await open_session(tmp_path, None)
    try:
        messages = [message async for message in session.ask(ASK)]
    finally:
        await session.close()
        SessionFiles(cwd).delete(session_id)
    kinds = [type(message) for message in messages]
    started = kinds.index(ToolStarted)
    completed = kinds.index(ToolCall)
    deltas = [m for m in messages if isinstance(m, ToolInputDelta)]
    assert started < kinds.index(ToolInputDelta) < completed, "no input_json_delta before the call"
    assert len(deltas) >= 2
    call = messages[completed]
    stream = SpeakStream()
    decoded = "".join(stream.feed(d.partial_json) for d in deltas if d.name.endswith("speak"))
    rest, whole = stream.finish(call.input)
    assert decoded + rest == whole.rstrip() == calls[0]["text"].rstrip()
    assert isinstance(messages[-1], RunResult) and not messages[-1].is_error


@pytest.mark.sdk
async def test_the_transcript_stores_the_call_and_its_result_and_a_notice_reads_as_stopped(
    tmp_path,
):
    session, calls, cwd, session_id = await open_session(tmp_path, "haiku")
    try:
        first = [message async for message in session.ask(ASK)]
        call_id = next(m for m in first if isinstance(m, ToolCall)).id
        stored = entries(cwd, session_id)
        assistant = [
            block
            for entry in stored
            if entry.get("type") == "assistant"
            for block in entry["message"]["content"]
            if block.get("type") == "tool_use" and block["id"] == call_id
        ]
        result = [
            block
            for entry in stored
            if entry.get("type") == "user" and isinstance(entry["message"]["content"], list)
            for block in entry["message"]["content"]
            if block.get("type") == "tool_result" and block["tool_use_id"] == call_id
        ]
        assert len(assistant) == 1 and len(result) == 1
        line = SpeechLine(
            id="S1", tool_use_id=call_id, text=calls[0]["text"], status="cut", spoken="The sea"
        )
        notice = SpeechNotice(owner()).render([line])
        reply = ""
        async for message in session.ask(
            f"{notice}\n[Person: Alex]: What happened to your last line?"
        ):
            if isinstance(message, TextDelta):
                reply += message.text
    finally:
        await session.close()
        SessionFiles(cwd).delete(session_id)
    assert "stop" in reply.lower(), reply
