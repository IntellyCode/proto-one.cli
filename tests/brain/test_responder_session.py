import pytest

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder_session import ResponderSession
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.config import JarvisConfig
from jarvis.contracts import AnswerUnit, ThinkingParagraph
from jarvis.memory import MemoryStore
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from tests.brain.fakes import FakeTasks
from tests.fakes import FakeClaudeGateway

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
    )


@pytest.fixture
async def session(gateway: FakeClaudeGateway, tools: JarvisTools, config: JarvisConfig, tmp_path):
    gateway.script(
        "responder",
        [
            ThinkingStarted(),
            ThinkingDelta(text="Checking the task list.\n\n"),
            ToolCall(name="mcp__jarvis__task_status", input={}),
            TextDelta(text="All "),
            TextDelta(text="quiet."),
            RESULT,
        ],
    )
    session = ResponderSession(gateway, tools, config.responder, tmp_path, "responder-1")
    await session.open(SessionPrompt(path=tmp_path / "prompt.md", injected_ids=[]))
    return session


async def test_open_passes_the_responder_options(session, gateway, tools, tmp_path):
    [options] = gateway.opens
    assert options["role"] == "responder"
    assert options["effort"] == "high"
    assert options["job_id"] == "responder-1"
    assert options["system_prompt"] == tmp_path / "prompt.md"
    assert options["cwd"] == tmp_path
    assert options["max_turns"] == 4
    assert options["partial"] is True
    assert options["thinking"] == "adaptive"
    assert options["auto_compact"] is False
    assert options["mcp"]["name"] == "jarvis"
    assert options["mcp_tools"] == tools.names
    assert "tools" not in options


async def test_stream_yields_answer_sentences_and_thinking_paragraphs(session, gateway):
    context = TurnContext(text="<jarvis-context>\n[time] Now\n</jarvis-context>", injected_ids=[])
    events = [event async for event in session.stream("Anything running?", context)]
    assert events == [
        ThinkingParagraph(text="Checking the task list.\n\n"),
        AnswerUnit(text="All quiet."),
    ]
    assert session.result == RESULT
    assert gateway.sessions[0].prompts == ["Anything running?"]
    assert await gateway.opens[0]["prompt_context"]() == context.text


async def test_interrupt_and_close_reach_the_sdk_session(session, gateway):
    await session.interrupt()
    await session.close()
    assert gateway.sessions[0].interrupts == 1
    assert gateway.sessions[0].closed
