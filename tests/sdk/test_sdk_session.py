import asyncio
from dataclasses import replace

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolUseBlock,
)

from jarvis.bus import EventBus
from jarvis.contracts import SdkRunRecorded
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from tests.fakes import FakeRunSink


class StubClient:
    """`ClaudeSDKClient` stand-in that serves a preloaded message queue."""

    def __init__(self, partial: bool, messages: list):
        self.options = ClaudeAgentOptions(
            model="haiku", effort="low", include_partial_messages=partial
        )
        self.queue: asyncio.Queue = asyncio.Queue()
        for message in messages:
            self.queue.put_nowait(message)
        self.prompts: list[str] = []
        self.interrupts = 0
        self.disconnected = False

    async def query(self, prompt: str):
        """Records `prompt`."""
        self.prompts.append(prompt)

    async def receive_messages(self):
        """Yields the queued messages, waiting for more once it is empty."""
        while True:
            yield await self.queue.get()

    async def interrupt(self):
        """Counts the interrupt."""
        self.interrupts += 1

    async def disconnect(self):
        """Marks the client disconnected."""
        self.disconnected = True


def delta(text: str) -> StreamEvent:
    event = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}
    return StreamEvent(uuid="u", session_id="s-1", event=event)


THINKING_START = StreamEvent(
    uuid="u",
    session_id="s-1",
    event={"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}},
)
THINKING = StreamEvent(
    uuid="u",
    session_id="s-1",
    event={
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "thinking_delta", "thinking": "I'm weighing the kink.\n\n"},
    },
)
SIGNATURE = StreamEvent(
    uuid="u",
    session_id="s-1",
    event={"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta"}},
)
TEXT_START = StreamEvent(
    uuid="u",
    session_id="s-1",
    event={"type": "content_block_start", "index": 1, "content_block": {"type": "text"}},
)
TOOL_USE = AssistantMessage(
    content=[ToolUseBlock(id="t-1", name="Read", input={"file_path": "/wiki/a.md"})],
    model="claude-haiku-5-5",
)
TEXT = AssistantMessage(content=[TextBlock(text="Hello there.")], model="claude-haiku-5-5")
RESULT = ResultMessage(
    subtype="success",
    duration_ms=900,
    duration_api_ms=800,
    is_error=False,
    num_turns=2,
    session_id="s-1",
    stop_reason="end_turn",
    total_cost_usd=0.002,
    result="Hello there.",
)
RUN_RESULT = RunResult(
    session_id="s-1",
    num_turns=2,
    cost_usd=0.002,
    stop_reason="end_turn",
    is_error=False,
    result="Hello there.",
)


def session(client: StubClient, sink: FakeRunSink | None = None) -> SdkSession:
    bus = EventBus(asyncio.get_running_loop())
    return SdkSession(client, "responder", "C-1", sink or FakeRunSink(), bus)


async def test_partial_stream_yields_deltas_tool_calls_and_result():
    client = StubClient(
        True,
        [
            THINKING_START,
            THINKING,
            SIGNATURE,
            TEXT_START,
            delta("Hello "),
            TOOL_USE,
            delta("there."),
            TEXT,
            RESULT,
        ],
    )
    messages = [m async for m in session(client).ask("hi")]
    assert messages == [
        ThinkingStarted(),
        ThinkingDelta(text="I'm weighing the kink.\n\n"),
        TextDelta(text="Hello "),
        ToolCall(name="Read", input={"file_path": "/wiki/a.md"}),
        TextDelta(text="there."),
        RUN_RESULT,
    ]
    assert client.prompts == ["hi"]


async def test_the_result_reports_the_context_of_the_last_model_call():
    def call(fresh: int, read: int, created: int) -> dict:
        return {
            "input_tokens": fresh,
            "cache_read_input_tokens": read,
            "cache_creation_input_tokens": created,
        }

    usage = {**call(6, 9_000, 400), "iterations": [call(2, 5_000, 0), call(4, 4_000, 400)]}
    single = call(4, 5_106, 78)
    for reported, tokens in ((usage, 4_404), (single, 5_188), (None, None)):
        result = replace(RESULT, usage=reported)
        _, run = await session(StubClient(False, [TEXT, result])).text("hi")
        assert run.context_tokens == tokens


async def test_full_messages_yield_assistant_text():
    client = StubClient(False, [TOOL_USE, TEXT, RESULT])
    text, result = await session(client).text("hi")
    assert text == "Hello there."
    assert result == RUN_RESULT


async def test_result_is_recorded_and_published():
    sink = FakeRunSink()
    bus = EventBus(asyncio.get_running_loop())
    recorded = bus.subscribe(SdkRunRecorded)
    client = StubClient(True, [delta("Hi"), RESULT])
    await SdkSession(client, "responder", "C-1", sink, bus).text("hi")
    [run] = sink.runs
    assert run.run_id.startswith("S-")
    assert (run.role, run.model, run.effort, run.job_id) == ("responder", "haiku", "low", "C-1")
    assert (run.num_turns, run.cost_usd, run.stop_reason) == (2, 0.002, "end_turn")
    assert not run.is_error
    assert run.started_ts <= run.finished_ts
    event = await asyncio.wait_for(anext(recorded.__aiter__()), 1.0)
    assert event.record == run


async def test_interrupt_drains_and_meters_the_running_query():
    sink = FakeRunSink()
    client = StubClient(True, [delta("One "), delta("two "), delta("three"), RESULT])
    sdk_session = session(client, sink)
    stream = sdk_session.ask("count")
    assert await anext(stream) == TextDelta(text="One ")
    await sdk_session.interrupt()
    assert [m async for m in stream] == []
    assert client.interrupts == 1
    assert client.queue.empty()
    assert len(sink.runs) == 1


async def test_interrupt_while_idle_sends_nothing():
    client = StubClient(True, [])
    await session(client).interrupt()
    assert client.interrupts == 0


async def test_close_disconnects():
    client = StubClient(True, [])
    await session(client).close()
    assert client.disconnected


async def test_each_run_costs_the_rise_of_the_session_running_total():
    sink = FakeRunSink()
    first, second = replace(RESULT, total_cost_usd=0.04), replace(RESULT, total_cost_usd=0.07)
    client = StubClient(True, [delta("One"), first, delta("Two"), second])
    sdk_session = session(client, sink)
    _, run_one = await sdk_session.text("one")
    _, run_two = await sdk_session.text("two")
    assert [run.cost_usd for run in sink.runs] == [0.04, pytest.approx(0.03)]
    assert (run_one.cost_usd, run_two.cost_usd) == (0.04, pytest.approx(0.03))


async def test_an_interrupted_run_that_repeats_the_total_costs_nothing():
    sink = FakeRunSink()
    first = replace(RESULT, total_cost_usd=0.04)
    repeat = replace(RESULT, total_cost_usd=0.04, is_error=True)
    client = StubClient(True, [first, delta("cut"), repeat])
    sdk_session = session(client, sink)
    await sdk_session.text("one")
    stream = sdk_session.ask("two")
    await anext(stream)
    await sdk_session.interrupt()
    assert [run.cost_usd for run in sink.runs] == [0.04, 0.0]
