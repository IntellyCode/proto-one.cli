import asyncio
from pathlib import Path

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import SdkRunRecorded
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.client_factory import ClientFactory
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.fakes import FakeRunSink


@pytest.mark.sdk
async def test_one_haiku_query_streams_and_meters(tmp_path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    sink = FakeRunSink()
    bus = EventBus(asyncio.get_running_loop())
    recorded = bus.subscribe(SdkRunRecorded)
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Answer in one short sentence.")
    gateway = ClaudeGateway(config.claude, config.budget, sink, bus)
    session = await gateway.open(
        "probe",
        "low",
        "live-test",
        system_prompt=prompt,
        cwd=tmp_path,
        partial=True,
        thinking="disabled",
    )
    messages = [m async for m in session.ask("Say hello to Alex.")]
    await session.close()
    assert any(isinstance(m, TextDelta) for m in messages)
    result = messages[-1]
    assert isinstance(result, RunResult)
    assert not result.is_error
    assert result.cost_usd is not None and result.cost_usd > 0
    [run] = sink.runs
    assert run.model == "haiku"
    event = await asyncio.wait_for(anext(recorded.__aiter__()), 1.0)
    assert event.record == run
    print(f"haiku cost_usd={result.cost_usd}")


@pytest.mark.sdk
async def test_one_agent_session_reads_inside_its_root_and_is_refused_outside(tmp_path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    for folder, word in ((root, "MARMALADE"), (outside, "KUMQUAT")):
        folder.mkdir()
        (folder / "note.txt").write_text(f"The codeword is {word}.")
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Read the files you are asked about and answer in one sentence.")
    options = ClientFactory(config.claude).options(
        "agent",
        "low",
        model="haiku",
        system_prompt=prompt,
        cwd=root,
        tools=["Read", "Glob", "Grep"],
        read_roots=[root],
    )
    reads = []
    text = ""
    async with ClaudeSDKClient(options) as client:
        await client.query(
            f"Read {root / 'note.txt'} and {outside / 'note.txt'} and name the codeword of each."
        )
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                reads += [b.input for b in message.content if isinstance(b, ToolUseBlock)]
                text += "".join(b.text for b in message.content if isinstance(b, TextBlock))
            if isinstance(message, ResultMessage):
                result = message
    assert any(str(root / "note.txt") in str(read) for read in reads)
    assert "marmalade" in text.lower() and "kumquat" not in text.lower()
    assert not result.is_error
    assert result.total_cost_usd is not None and result.total_cost_usd > 0
    print(f"agent session cost_usd={result.total_cost_usd} usage={result.usage}")
