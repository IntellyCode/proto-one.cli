import asyncio

import pytest

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder_session import ResponderSession
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.config import JarvisConfig
from jarvis.contracts import AnswerUnit
from jarvis.memory import MemoryStore
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted
from tests.brain.fakes import FakeTasks, make_task_tools
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Hold

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)


@pytest.fixture
def tools(tasks: FakeTasks, context: ContextAssembler, memory: MemoryStore) -> JarvisTools:
    return JarvisTools(
        tasks,
        context,
        lambda: (None, None),
        None,
        memory.memories,
        memory.turns,
        memory.embedder,
        None,
        lambda: "responder-1",
        lambda name, args, result: None,
        task_tools=make_task_tools(tasks, memory.turns),
    )


async def opened(
    gateway: FakeClaudeGateway,
    tools: JarvisTools,
    config: JarvisConfig,
    tmp_path,
    read_files: bool = True,
):
    session = ResponderSession(
        gateway,
        tools,
        config.responder.model_copy(update={"read_files": read_files}),
        read_roots=[tmp_path],
        deny=["**/.env"],
        settings=tmp_path / "read.settings.json",
        cwd=tmp_path,
        job_id="responder-1",
    )
    await session.open(SessionPrompt(path=tmp_path / "prompt.md", injected_ids=[]))
    return session


@pytest.fixture
async def session(gateway: FakeClaudeGateway, tools: JarvisTools, config: JarvisConfig, tmp_path):
    gateway.script(
        "responder",
        [
            ThinkingStarted(),
            ThinkingDelta(text="Checking the task list.\n\n"),
            TextDelta(text="I'll look. "),
            TextDelta(text="Checking"),
            ToolStarted(name="mcp__jarvis__task_status"),
            ToolCall(name="mcp__jarvis__task_status", input={}),
            TextDelta(text="All "),
            TextDelta(text="quiet."),
            RESULT,
        ],
    )
    return await opened(gateway, tools, config, tmp_path)


async def test_open_passes_the_responder_options(session, gateway, tools, tmp_path, config):
    [options] = gateway.opens
    assert options["role"] == "responder"
    assert options["effort"] == config.responder.effort
    assert options["job_id"] == "responder-1"
    assert options["system_prompt"] == tmp_path / "prompt.md"
    assert options["cwd"] == tmp_path
    assert options["partial"] is True
    assert options["thinking"] == "adaptive"
    assert options["auto_compact"] is False
    assert options["mcp"]["name"] == "jarvis"
    assert options["mcp_tools"] == tools.names


async def test_the_session_holds_the_read_tools_over_its_folder(session, gateway, tmp_path):
    [options] = gateway.opens
    assert options["tools"] == ["Read", "Glob", "Grep"]
    assert options["read_roots"] == [tmp_path]
    assert options["deny"] == ["**/.env"]
    assert options["settings"] == tmp_path / "read.settings.json"


async def test_read_files_off_opens_without_tools(gateway, tools, config, tmp_path):
    gateway.script("responder", [RESULT])
    await opened(gateway, tools, config, tmp_path, read_files=False)
    [options] = gateway.opens
    assert options["tools"] == []


async def test_stream_yields_answer_sentences_and_releases_the_text_before_a_tool(
    session, gateway
):
    context = TurnContext(text="<jarvis-context>\n[time] Now\n</jarvis-context>", injected_ids=[])
    events = [event async for event in session.stream("Anything running?", context)]
    assert events == [
        AnswerUnit(text="I'll look. "),
        AnswerUnit(text="Checking "),
        AnswerUnit(text="All quiet."),
    ]
    assert session.result == RESULT
    assert gateway.sessions[0].prompts == ["Anything running?"]
    assert await gateway.opens[0]["prompt_context"]() == context.text


async def test_an_interrupted_stream_ends_without_the_rest_of_its_answer(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [TextDelta(text="First sentence. "), TextDelta(text="Second"), Hold()],
        [TextDelta(text="Again."), RESULT],
    )
    session = await opened(gateway, tools, config, tmp_path)
    events = []

    async def run():
        async for event in session.stream("Go.", TurnContext(text="", injected_ids=[])):
            events.append(event)
            if len(events) == 1:
                await session.interrupt()

    await asyncio.wait_for(run(), 2.0)
    assert events == [AnswerUnit(text="First sentence. ")]
    empty = TurnContext(text="", injected_ids=[])
    again = [event async for event in session.stream("Next.", empty)]
    assert again == [AnswerUnit(text="Again.")]


async def test_text_before_a_later_tool_call_drops_and_the_answer_speaks(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [
            TextDelta(text="I'll check both."),
            ToolStarted(name="mcp__jarvis__calendar_events"),
            ToolOutcome(tool_use_id="t-1", text="Two events.", is_error=False),
            TextDelta(text="Now the reminders."),
            ToolStarted(name="mcp__jarvis__reminders_open"),
            ToolOutcome(tool_use_id="t-2", text="One reminder.", is_error=False),
            TextDelta(text="Two meetings "),
            TextDelta(text="and one reminder."),
            RESULT,
        ],
    )
    session = await opened(gateway, tools, config, tmp_path)
    empty = TurnContext(text="", injected_ids=[])
    events = [event async for event in session.stream("What's tomorrow?", empty)]
    assert events == [
        AnswerUnit(text="I'll check both. "),
        AnswerUnit(text="Two meetings and one reminder."),
    ]
