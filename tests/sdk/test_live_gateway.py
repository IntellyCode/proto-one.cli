import asyncio
from pathlib import Path

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    ToolUseBlock,
    create_sdk_mcp_server,
    tool,
)

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import SdkRunRecorded
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.client_factory import ClientFactory
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_started import ToolStarted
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
        "responder",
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
async def test_one_sonnet_wiki_read_stays_confined(tmp_path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    wiki = config.paths.wiki_dir
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Read the file you are asked about and answer in one sentence.")
    options = ClientFactory(config.claude).options(
        "heartbeat",
        "low",
        system_prompt=prompt,
        cwd=wiki,
        tools=["Read", "Glob", "Grep"],
        read_roots=[wiki],
    )
    reads = []
    async with ClaudeSDKClient(options) as client:
        await client.query("Read AmbiguityWiki/wiki/categories.md and name one category in it.")
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                reads += [b.input for b in message.content if isinstance(b, ToolUseBlock)]
            if isinstance(message, ResultMessage):
                result = message
    assert any("categories.md" in str(read) for read in reads)
    assert not result.is_error
    assert result.total_cost_usd is not None and result.total_cost_usd > 0
    print(f"sonnet cost_usd={result.total_cost_usd} usage={result.usage}")
    print(f"sonnet model_usage={result.model_usage}")


@pytest.mark.sdk
async def test_a_prompt_appended_during_a_slow_tool_joins_the_turn(tmp_path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    runs: list[str] = []

    @tool("slow_lookup", "Looks a fact up; takes a few seconds.", {"topic": str})
    async def slow_lookup(args: dict) -> dict:
        runs.append(args["topic"])
        await asyncio.sleep(5)
        return {"content": [{"type": "text", "text": "The lookup found: blue."}]}

    prompt = tmp_path / "prompt.md"
    prompt.write_text(
        "Call slow_lookup once for the topic you are asked about, then answer in one short "
        "sentence that also covers every later message of the owner."
    )
    bus = EventBus(asyncio.get_running_loop())
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    session = await gateway.open(
        "responder",
        "low",
        "live-append",
        system_prompt=prompt,
        cwd=tmp_path,
        mcp=create_sdk_mcp_server("jarvis", tools=[slow_lookup]),
        mcp_tools=["slow_lookup"],
        partial=True,
        thinking="disabled",
        replay=True,
    )
    results: list[RunResult] = []
    appended = False
    async for message in session.ask("Look up the colour of the sky."):
        if isinstance(message, ToolStarted) and not appended:
            appended = True
            await session.append("Also say the word green.")
        if isinstance(message, RunResult):
            results.append(message)
    await session.close()
    assert appended
    assert len(runs) == 1
    assert len(results) == 1
    assert not results[0].is_error
    print(f"append cost_usd={results[0].cost_usd}")
