import asyncio
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import SdkRunRecorded
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.tool_call import ToolCall
from jarvis.tools import Access, Toolset
from tests.fakes import FakeRunSink


@pytest.mark.sdk
async def test_one_haiku_query_streams_and_meters(tmp_path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    sink = FakeRunSink()
    bus = EventBus(asyncio.get_running_loop())
    recorded = bus.subscribe(SdkRunRecorded)
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Answer in one short sentence.")
    gateway = ClaudeGateway(config.claude, sink, bus)
    text, result = await gateway.ask_once(
        "probe", "Say hello to Alex.", prompt, tmp_path, 0.5, effort="low", job_id="live-test"
    )
    assert text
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
    gateway = ClaudeGateway(
        config.claude,
        FakeRunSink(),
        EventBus(asyncio.get_running_loop()),
        access=Access([root], [], config.access.deny_read),
    )
    session = await gateway.open_agent(
        "live-agent",
        model="haiku",
        effort="low",
        system_prompt=prompt,
        cwd=root,
        toolset=Toolset([], 60.0),
        add_dirs=[],
        settings=tmp_path / "agent.settings.json",
        tool_search=False,
        plugins=[],
        fenced_tools=[],
        resume=None,
    )
    reads = []
    text = ""
    async for message in session.ask(
        f"Read {root / 'note.txt'} and {outside / 'note.txt'} and name the codeword of each."
    ):
        match message:
            case ToolCall():
                reads.append(message.input)
            case AssistantText():
                text += message.text
            case RunResult():
                result = message
    await session.close()
    assert any(str(root / "note.txt") in str(read) for read in reads)
    assert "marmalade" in text.lower() and "kumquat" not in text.lower()
    assert not result.is_error
    assert result.cost_usd is not None and result.cost_usd > 0
    print(f"agent session cost_usd={result.cost_usd}")
