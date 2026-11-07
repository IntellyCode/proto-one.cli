import asyncio
from pathlib import Path

import pytest
from claude_agent_sdk import AssistantMessage, ClaudeSDKClient, ResultMessage, ToolUseBlock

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
        "bridge",
        "low",
        "live-test",
        system_prompt=prompt,
        cwd=tmp_path,
        max_turns=1,
        partial=True,
        thinking="disabled",
        stateless=True,
    )
    messages = [m async for m in session.ask("Say hello to Denis.")]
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
        max_turns=3,
        tools=["Read", "Glob", "Grep"],
        confine=[wiki],
        stateless=True,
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
