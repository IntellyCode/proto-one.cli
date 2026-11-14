import asyncio
from dataclasses import replace

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    CLIConnectionError,
    RateLimitEvent,
    RateLimitInfo,
    ResultError,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import SdkRunRecorded
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted
from jarvis.sdk.usage_gate import UsageGate
from jarvis.sdk.usage_paused_error import UsagePausedError
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner
from tests.sdk.fakes import Clock, MemoryUsageStore, usage_config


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
TOOL_START = StreamEvent(
    uuid="u",
    session_id="s-1",
    event={
        "type": "content_block_start",
        "index": 2,
        "content_block": {"type": "tool_use", "id": "t-1", "name": "Read", "input": {}},
    },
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
    subtype="success",
    is_error=False,
    result="Hello there.",
)


def session(client: StubClient, sink: FakeRunSink | None = None) -> SdkSession:
    bus = EventBus(asyncio.get_running_loop())
    return SdkSession(client, "responder", "C-1", sink or FakeRunSink(), bus)


async def guarded() -> UsageGate:
    async def sleep(delay: float):
        pass

    return UsageGate(usage_config(), MemoryUsageStore(), owner(), Clock(), sleep)


LIMIT = replace(
    RESULT,
    is_error=True,
    api_error_status=429,
    result="You've hit your 5-hour limit · resets 3:15am",
)


class ClosingClient(StubClient):
    """`StubClient` whose message stream ends after its queued messages."""

    def __init__(self, partial: bool, messages: list):
        super().__init__(partial, messages)
        self._closing = list(messages)

    async def receive_messages(self):
        """Yields the queued messages, then ends."""
        for message in self._closing:
            yield message


class ConnectionClient(StubClient):
    """`StubClient` whose message stream raises `CLIConnectionError`."""

    def __init__(self):
        super().__init__(True, [])

    async def receive_messages(self):
        """Raises the connection error."""
        raise CLIConnectionError("connection dropped")
        if False:
            yield


class ErrorClient(StubClient):
    """`StubClient` whose message stream raises `ResultError` with `data`."""

    def __init__(self, data: dict):
        super().__init__(True, [])
        self.data = data

    async def receive_messages(self):
        """Raises the error carrying `data`."""
        raise ResultError("failed", self.data)
        if False:
            yield


ABORTED = replace(RESULT, is_error=True, subtype="error_during_execution", result="Interrupted")
REPAIR_RESULT = replace(RESULT, result="Actually, it is from 2019.")
SCRIPTS = {
    "one": [delta("The paper is from 2021.")],
    "two": [delta("Actually, it is from 2019."), REPAIR_RESULT],
}


class SteerClient(StubClient):
    """`StubClient` that serves a script per prompt and a late reply on interrupt."""

    def __init__(self):
        super().__init__(True, [])

    async def query(self, prompt: str):
        """Records `prompt` and queues its script after a short delay."""
        self.prompts.append(prompt)
        await asyncio.sleep(0.01)
        for message in SCRIPTS[prompt]:
            self.queue.put_nowait(message)

    async def interrupt(self):
        """Queues a late delta and an aborted result after a short delay."""
        self.interrupts += 1
        await asyncio.sleep(0.01)
        for message in (delta("late"), ABORTED):
            self.queue.put_nowait(message)


async def test_partial_stream_yields_deltas_tool_calls_and_result():
    client = StubClient(
        True,
        [
            THINKING_START,
            THINKING,
            SIGNATURE,
            TEXT_START,
            delta("Hello "),
            TOOL_START,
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
        ToolStarted(name="Read"),
        ToolCall(name="Read", input={"file_path": "/wiki/a.md"}, id="t-1"),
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


async def test_an_ended_stream_raises_connection_trouble():
    """An ended stream yields what arrived and raises `ConnectionTroubleError`.

    The cases are an empty stream and a stream ending after one sentence.
    """
    for scripted, expected in (([], []), ([delta("Hello.")], [TextDelta(text="Hello.")])):
        messages = []
        with pytest.raises(ConnectionTroubleError):
            async for message in session(ClosingClient(True, scripted)).ask("hi"):
                messages.append(message)
        assert messages == expected


async def test_interrupt_returns_when_the_stream_ends():
    client = ClosingClient(True, [delta("One ")])
    sdk_session = session(client)
    stream = sdk_session.ask("count")
    assert await anext(stream) == TextDelta(text="One ")
    await sdk_session.interrupt()
    assert client.interrupts == 1
    await stream.aclose()


async def test_full_messages_yield_assistant_text():
    client = StubClient(False, [TOOL_USE, TEXT, RESULT])
    text, result = await session(client).text("hi")
    assert text == "Hello there."
    assert result == RUN_RESULT


async def test_a_string_user_message_becomes_a_prompt_echo():
    client = StubClient(True, [UserMessage(content="Also say DONE-TWO."), RESULT])
    messages = [message async for message in session(client).ask("hi")]
    assert messages == [PromptEcho(text="Also say DONE-TWO."), RUN_RESULT]


async def test_a_tool_result_becomes_a_tool_outcome():
    tool_result = UserMessage(
        content=[ToolResultBlock(tool_use_id="t1", content="1\tline 1", is_error=None)]
    )
    client = StubClient(False, [tool_result, RESULT])
    messages = [message async for message in session(client).ask("hi")]
    assert messages == [
        ToolOutcome(tool_use_id="t1", text="1\tline 1", is_error=False),
        RUN_RESULT,
    ]


async def test_list_content_of_a_tool_result_joins_its_text_parts():
    content = [
        {"type": "text", "text": "alpha"},
        {"type": "image"},
        {"type": "text", "text": "beta"},
    ]
    tool_result = UserMessage(
        content=[ToolResultBlock(tool_use_id="t1", content=content, is_error=True)]
    )
    client = StubClient(False, [tool_result, RESULT])
    messages = [message async for message in session(client).ask("hi")]
    assert messages[0] == ToolOutcome(
        tool_use_id="t1", text="alpha\n[image]\nbeta", is_error=True
    )


async def test_a_tool_result_with_no_content_reads_empty():
    tool_result = UserMessage(content=[ToolResultBlock(tool_use_id="t1", content=None)])
    client = StubClient(False, [tool_result, RESULT])
    messages = [message async for message in session(client).ask("hi")]
    assert messages[0] == ToolOutcome(tool_use_id="t1", text="", is_error=False)


async def test_a_tool_result_goes_to_the_debug_log_cut_to_the_count():
    call = AssistantMessage(
        content=[ToolUseBlock(id="t1", name="recall_about", input={"query": "urns"})],
        model="claude-haiku-5-5",
    )
    tool_result = UserMessage(
        content=[ToolResultBlock(tool_use_id="t1", content="abcdefgh", is_error=None)]
    )
    client = StubClient(False, [call, tool_result, RESULT])
    records = []
    sink = logger.add(records.append, level="DEBUG")
    bus = EventBus(asyncio.get_running_loop())
    sdk = SdkSession(client, "responder", "C-1", FakeRunSink(), bus, log_chars=5)
    messages = [message async for message in sdk.ask("hi")]
    logger.remove(sink)
    assert any("recall_about returned: abcde" in record for record in records)
    assert not any("abcdef" in record for record in records)
    assert messages[1] == ToolOutcome(tool_use_id="t1", text="abcdefgh", is_error=False)


async def test_a_session_without_log_chars_logs_no_tool_result():
    tool_result = UserMessage(
        content=[ToolResultBlock(tool_use_id="t1", content="abcdefgh", is_error=None)]
    )
    client = StubClient(False, [tool_result, RESULT])
    records = []
    sink = logger.add(records.append, level="DEBUG")
    messages = [message async for message in session(client).ask("hi")]
    logger.remove(sink)
    assert messages[0] == ToolOutcome(tool_use_id="t1", text="abcdefgh", is_error=False)
    assert not any("abcdefgh" in record for record in records)


async def test_an_error_result_says_so():
    call = AssistantMessage(
        content=[ToolUseBlock(id="t1", name="Read", input={"file_path": "/n/a.md"})],
        model="claude-haiku-5-5",
    )
    tool_result = UserMessage(
        content=[ToolResultBlock(tool_use_id="t1", content="missing", is_error=True)]
    )
    client = StubClient(False, [call, tool_result, RESULT])
    records = []
    sink = logger.add(records.append, level="DEBUG")
    bus = EventBus(asyncio.get_running_loop())
    sdk = SdkSession(client, "responder", "C-1", FakeRunSink(), bus, log_chars=200)
    messages = [message async for message in sdk.ask("hi")]
    logger.remove(sink)
    assert any("Read returned an error: missing" in record for record in records)
    assert messages[1] == ToolOutcome(tool_use_id="t1", text="missing", is_error=True)


async def test_a_tool_call_carries_its_id():
    call = AssistantMessage(
        content=[ToolUseBlock(id="t9", name="Read", input={"file_path": "/n/a.md"})],
        model="claude-haiku-5-5",
    )
    client = StubClient(False, [call, RESULT])
    messages = [message async for message in session(client).ask("hi")]
    assert messages[0] == ToolCall(name="Read", input={"file_path": "/n/a.md"}, id="t9")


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


async def parked(client: StubClient, prompts: int):
    while len(client.prompts) < prompts:
        await asyncio.sleep(0)
    await asyncio.sleep(0)


STALE = replace(RESULT, result="Stale.", total_cost_usd=0.001)
FRESH = replace(RESULT, result="Fresh.", total_cost_usd=0.003)


async def test_a_query_after_a_cancelled_query_gets_its_own_reply():
    client = StubClient(True, [])
    sdk_session = session(client)
    first = asyncio.create_task(sdk_session.text("one"))
    await parked(client, 1)
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    for message in (delta("Stale."), STALE, delta("Fresh."), FRESH):
        client.queue.put_nowait(message)
    messages = [message async for message in sdk_session.ask("two")]
    assert messages[:-1] == [TextDelta(text="Fresh.")]
    assert messages[-1].result == "Fresh."
    assert client.interrupts == 1


async def test_a_query_after_a_cancelled_interrupt_gets_its_own_reply():
    client = StubClient(True, [delta("Stale.")])
    sdk_session = session(client)
    stream = sdk_session.ask("one")
    assert await anext(stream) == TextDelta(text="Stale.")
    drain = asyncio.create_task(sdk_session.interrupt())
    while client.interrupts < 1:
        await asyncio.sleep(0)
    await asyncio.sleep(0)
    drain.cancel()
    await asyncio.gather(drain, return_exceptions=True)
    await stream.aclose()
    for message in (STALE, delta("Fresh."), FRESH):
        client.queue.put_nowait(message)
    messages = [message async for message in sdk_session.ask("two")]
    assert messages[:-1] == [TextDelta(text="Fresh.")]
    assert messages[-1].result == "Fresh."


async def pump_queries(sdk_session: SdkSession, first: asyncio.Event):
    """Collects the messages of `one`, then at once the messages of `two`."""
    one = []
    async for message in sdk_session.ask("one"):
        one.append(message)
        first.set()
    two = [message async for message in sdk_session.ask("two")]
    return one, two


async def test_an_interrupt_drains_only_the_query_in_flight():
    client = SteerClient()
    sdk_session = session(client)
    first = asyncio.Event()
    pump = asyncio.create_task(pump_queries(sdk_session, first))
    await asyncio.wait_for(first.wait(), 1.0)
    await sdk_session.interrupt()
    one, two = await asyncio.wait_for(pump, 1.0)
    assert one[0] == TextDelta(text="The paper is from 2021.")
    assert two[0] == TextDelta(text="Actually, it is from 2019.")
    repair = RUN_RESULT.model_copy(update={"cost_usd": 0.0, "result": "Actually, it is from 2019."})
    assert two[1:] == [repair]


async def test_interrupt_while_idle_sends_nothing():
    client = StubClient(True, [])
    await session(client).interrupt()
    assert client.interrupts == 0


async def test_close_disconnects():
    client = StubClient(True, [])
    await session(client).close()
    assert client.disconnected


async def test_a_connection_failure_raises_connection_trouble():
    client = ConnectionClient()
    with pytest.raises(ConnectionTroubleError):
        [message async for message in session(client).ask("hi")]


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


async def test_a_limit_result_pauses_the_gate_and_raises_the_refusal_line():
    gate = await guarded()
    bus = EventBus(asyncio.get_running_loop())
    client = StubClient(True, [delta("Hi"), LIMIT])
    stream = SdkSession(client, "responder", "C-1", FakeRunSink(), bus, gate=gate).ask("hi")
    assert await anext(stream) == TextDelta(text="Hi")
    assert isinstance(await anext(stream), RunResult)
    with pytest.raises(UsagePausedError, match="I start again after 3:15am"):
        await anext(stream)
    assert not gate.available


async def test_a_successful_result_clears_a_pause():
    gate = await guarded()
    await gate.observe_limit(LIMIT.result)
    bus = EventBus(asyncio.get_running_loop())
    client = StubClient(True, [RESULT])
    session = SdkSession(client, "responder", "C-1", FakeRunSink(), bus, gate=gate)
    await session.text("hi")
    assert gate.available


async def test_the_throttle_sentence_leaves_the_gate_available():
    gate = await guarded()
    throttle = replace(
        RESULT,
        is_error=True,
        api_error_status=429,
        result="Server is temporarily limiting requests (not your usage limit)",
    )
    bus = EventBus(asyncio.get_running_loop())
    stream = SdkSession(
        StubClient(True, [throttle]), "responder", "C-1", FakeRunSink(), bus, gate=gate
    ).ask("hi")
    assert isinstance(await anext(stream), RunResult)
    with pytest.raises(ConnectionTroubleError):
        await anext(stream)
    assert gate.available


async def test_an_error_result_raises_connection_trouble_after_its_run_result():
    error = replace(RESULT, is_error=True, result="Request timed out")
    stream = session(StubClient(True, [error])).ask("hi")
    run = await anext(stream)
    assert isinstance(run, RunResult)
    assert run.is_error
    with pytest.raises(ConnectionTroubleError):
        await anext(stream)


async def test_a_cut_query_ending_in_an_error_result_ends_quietly():
    error = replace(RESULT, is_error=True, result="Interrupted")
    client = StubClient(True, [delta("One "), error])
    sdk_session = session(client)
    stream = sdk_session.ask("count")
    assert await anext(stream) == TextDelta(text="One ")
    await sdk_session.interrupt()
    assert [m async for m in stream] == []


async def test_a_rejected_rate_limit_event_pauses_until_its_reset():
    gate = await guarded()
    info = RateLimitInfo(status="rejected", resets_at=1_060_000.0, rate_limit_type="five_hour")
    event = RateLimitEvent(rate_limit_info=info, uuid="u", session_id="s-1")
    bus = EventBus(asyncio.get_running_loop())
    client = StubClient(True, [event, LIMIT])
    with pytest.raises(UsagePausedError):
        [
            message
            async for message in SdkSession(
                client, "responder", "C-1", FakeRunSink(), bus, gate=gate
            ).ask("hi")
        ]
    assert gate.seconds_until_probe() == pytest.approx(60_060.0)
    assert gate.state == "paused_until"


async def test_a_result_error_carrying_a_limit_pauses_the_gate():
    gate = await guarded()
    client = ErrorClient(
        {"is_error": True, "api_error_status": 429, "result": "You're out of usage credits"}
    )
    bus = EventBus(asyncio.get_running_loop())
    with pytest.raises(UsagePausedError):
        [
            message
            async for message in SdkSession(
                client, "responder", "C-1", FakeRunSink(), bus, gate=gate
            ).ask("hi")
        ]
    assert not gate.available


async def test_send_leaves_the_query_running_and_receive_returns_each_result():
    client = ClosingClient(True, [delta("Hello "), RESULT, delta("Again."), REPAIR_RESULT])
    sdk = session(client)
    await sdk.send("one")
    await sdk.send("two")
    messages = [message async for message in sdk.receive()]
    assert client.prompts == ["one", "two"]
    assert client.interrupts == 0
    assert [message.result for message in messages if isinstance(message, RunResult)] == [
        "Hello there.",
        "Actually, it is from 2019.",
    ]
