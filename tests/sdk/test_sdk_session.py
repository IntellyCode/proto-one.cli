import asyncio
from dataclasses import replace

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    CLIConnectionError,
    RateLimitEvent,
    RateLimitInfo,
    ResultMessage,
    StreamEvent,
    TaskNotificationMessage,
    TaskStartedMessage,
    TaskUpdatedMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import SdkRunRecorded
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError, SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_input_delta import ToolInputDelta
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
        ToolStarted(name="Read", tool_use_id="t-1"),
        ToolCall(name="Read", input={"file_path": "/wiki/a.md"}, id="t-1"),
        TextDelta(text="there."),
        RUN_RESULT,
    ]
    assert client.prompts == ["hi"]


def input_delta(index: int, fragment: str) -> StreamEvent:
    event = {
        "type": "content_block_delta",
        "index": index,
        "delta": {"type": "input_json_delta", "partial_json": fragment},
    }
    return StreamEvent(uuid="u", session_id="s-1", event=event)


async def test_a_tool_block_streams_its_input_fragments_under_the_blocks_name():
    client = StubClient(
        True,
        [
            TOOL_START,
            input_delta(2, '{"file_'),
            input_delta(2, 'path": "/a.md"}'),
            TOOL_USE,
            RESULT,
        ],
    )
    messages = [m async for m in session(client).ask("hi")]
    assert messages[:3] == [
        ToolStarted(name="Read", tool_use_id="t-1"),
        ToolInputDelta(name="Read", tool_use_id="t-1", partial_json='{"file_'),
        ToolInputDelta(name="Read", tool_use_id="t-1", partial_json='path": "/a.md"}'),
    ]


async def test_an_input_fragment_of_an_unannounced_block_yields_nothing():
    client = StubClient(True, [input_delta(7, '{"x": 1}'), RESULT])
    assert [m async for m in session(client).ask("hi")] == [RUN_RESULT]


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


async def test_a_prompt_of_blocks_echoes_its_query_text_alone():
    echo = UserMessage(
        content=[TextBlock(text="[Lead] Write it there."), TextBlock(text="This image is...")]
    )
    client = StubClient(False, [echo, RESULT])
    messages = [message async for message in session(client).ask("hi")]
    assert messages == [PromptEcho(text="[Lead] Write it there."), RUN_RESULT]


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
    sdk = SdkSession(client, "responder", "C-1", FakeRunSink(), bus)
    messages = [message async for message in sdk.ask("hi")]
    logger.remove(sink)
    assert any(
        "Tool result: role=responder tool=Read outcome=error took_s=" in record
        for record in records
    )
    assert not any("missing" in record for record in records)
    assert messages[1] == ToolOutcome(tool_use_id="t1", text="missing", is_error=True)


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


async def collect(stream) -> list:
    return [message async for message in stream]


async def test_a_subagent_stream_yields_no_text_delta_of_the_main_thread():
    sub = replace(delta("sub text"), parent_tool_use_id="toolu-1")
    messages = [m async for m in session(StubClient(True, [sub, delta("Main."), RESULT])).ask("go")]
    assert [m for m in messages if isinstance(m, TextDelta)] == [TextDelta(text="Main.")]


async def test_the_point_follows_the_latest_main_thread_text_message():
    sub = AssistantMessage(
        content=[TextBlock(text="sub")],
        model="claude-haiku-5-5",
        parent_tool_use_id="t-1",
        session_id="s-1",
        uuid="u-sub",
    )
    main = replace(TEXT, session_id="s-1", uuid="u-2")
    client = StubClient(False, [main, sub, RESULT])
    sdk_session = session(client)
    assert sdk_session.point is None
    [m async for m in sdk_session.ask("hi")]
    assert sdk_session.point == ("s-1", "u-2")


def step(uuid: str, *blocks) -> AssistantMessage:
    return AssistantMessage(
        content=list(blocks), model="claude-haiku-5-5", session_id="s-1", uuid=uuid
    )


def calls(*ids: str) -> list[ToolUseBlock]:
    return [ToolUseBlock(id=call_id, name="Read", input={}) for call_id in ids]


def answer(uuid: str, *ids: str) -> UserMessage:
    return UserMessage(
        content=[ToolResultBlock(tool_use_id=i, content="ok", is_error=None) for i in ids],
        uuid=uuid,
    )


async def points(sdk_session: SdkSession) -> list:
    return [
        sdk_session.point
        async for message in sdk_session.ask("go")
        if isinstance(message, ToolOutcome | RunResult)
    ]


async def test_the_point_ignores_a_tool_call_message_and_a_thinking_only_message():
    thinking = ThinkingBlock(thinking="Weighing.", signature="")
    client = StubClient(False, [step("u-1", *calls("t-1")), step("u-2", thinking), RESULT])
    sdk_session = session(client)
    [m async for m in sdk_session.ask("go")]
    assert sdk_session.point is None


async def test_the_point_follows_the_tool_result_that_answers_the_last_open_call():
    client = StubClient(False, [step("u-1", *calls("t-1")), answer("u-2", "t-1"), RESULT])
    sdk_session = session(client)
    assert await points(sdk_session) == [("s-1", "u-2"), ("s-1", "u-2")]


async def test_the_point_waits_for_both_parallel_calls_to_answer():
    client = StubClient(
        False,
        [
            step("u-1", *calls("t-1")),
            step("u-1b", *calls("t-2")),
            answer("u-2", "t-1"),
            answer("u-3", "t-2"),
            RESULT,
        ],
    )
    assert await points(session(client)) == [None, ("s-1", "u-3"), ("s-1", "u-3")]


async def test_the_point_ignores_the_messages_read_after_an_abort():
    client = StubClient(
        False, [step("u-1", *calls("t-1")), answer("u-2", "t-1"), step("u-3", TextBlock(text="x"))]
    )
    sdk_session = session(client)
    client.queue.put_nowait(RESULT)
    stream = sdk_session.ask("go").__aiter__()
    await anext(stream)
    await sdk_session.abort()
    [m async for m in stream]
    assert sdk_session.point is None


async def test_the_point_skips_the_tool_result_of_an_injected_call():
    class ResultingClient(EchoingClient):
        async def query(self, prompt):
            await super().query(prompt)
            if not isinstance(prompt, str):
                self.queue.put_nowait(answer("u-inj", "t-inj"))

    injected = [
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": "t-inj", "name": "speak", "input": {}}],
            },
        },
        INJECTED[1],
    ]
    sdk_session = session(ResultingClient())
    [m async for m in sdk_session.ask("Good morning.", injected)]
    assert sdk_session.point != ("s-1", "u-inj")


async def test_keep_prompt_moves_the_point_to_the_prompt_echo_while_no_step_followed_it():
    echo = UserMessage(content="[Listening] hi", uuid="u-echo")
    sdk_session = session(StubClient(False, [echo, RESULT]))
    [m async for m in sdk_session.ask("hi")]
    assert sdk_session.point is None
    sdk_session.keep_prompt()
    assert sdk_session.point == ("s-1", "u-echo")


async def test_keep_prompt_leaves_the_point_a_step_set_after_the_echo():
    echo = UserMessage(content="hi", uuid="u-echo")
    main = replace(TEXT, session_id="s-1", uuid="u-2")
    sdk_session = session(StubClient(False, [echo, main, RESULT]))
    [m async for m in sdk_session.ask("hi")]
    sdk_session.keep_prompt()
    assert sdk_session.point == ("s-1", "u-2")


async def test_steps_list_each_completed_step_with_the_calls_answered_up_to_it():
    client = StubClient(
        False,
        [
            step("u-1", *calls("t-1")),
            answer("u-2", "t-1"),
            step("u-3", *calls("t-2", "t-3")),
            answer("u-4", "t-2"),
            answer("u-5", "t-3"),
            replace(TEXT, session_id="s-1", uuid="u-6"),
            RESULT,
        ],
    )
    sdk_session = session(client)
    [m async for m in sdk_session.ask("go")]
    assert [(entry.point, entry.tool_use_ids) for entry in sdk_session.steps] == [
        (("s-1", "u-2"), ("t-1",)),
        (("s-1", "u-5"), ("t-1", "t-2", "t-3")),
        (("s-1", "u-6"), ("t-1", "t-2", "t-3")),
    ]
    assert sdk_session.point == ("s-1", "u-6")


async def test_ask_resets_the_steps():
    client = StubClient(False, [step("u-1", *calls("t-1")), answer("u-2", "t-1"), RESULT])
    sdk_session = session(client)
    [m async for m in sdk_session.ask("go")]
    client.queue.put_nowait(step("u-3", TextBlock(text="x")))
    client.queue.put_nowait(RESULT)
    [m async for m in sdk_session.ask("again")]
    assert [entry.point for entry in sdk_session.steps] == [("s-1", "u-3")]


async def test_keep_prompt_puts_the_prompt_echo_first_in_the_steps():
    echo = UserMessage(content="hi", uuid="u-echo")
    main = replace(TEXT, session_id="s-1", uuid="u-2")
    sdk_session = session(StubClient(False, [echo, main, RESULT]))
    [m async for m in sdk_session.ask("hi")]
    sdk_session.keep_prompt()
    sdk_session.keep_prompt()
    assert [entry.point for entry in sdk_session.steps] == [("s-1", "u-echo"), ("s-1", "u-2")]
    assert sdk_session.point == ("s-1", "u-2")


async def test_the_steps_of_a_query_with_injected_calls_start_with_their_ids():
    class ResultingClient(EchoingClient):
        async def query(self, prompt):
            await super().query(prompt)
            if not isinstance(prompt, str):
                self.queue.put_nowait(answer("u-inj", "t-inj"))
                self.queue.put_nowait(replace(TEXT, session_id="s-1", uuid="u-2"))

    injected = [
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": "t-inj", "name": "speak", "input": {}}],
            },
        },
        INJECTED[1],
    ]
    sdk_session = session(ResultingClient())
    [m async for m in sdk_session.ask("Good morning.", injected)]
    assert [(entry.point, entry.tool_use_ids) for entry in sdk_session.steps] == [
        (("s-1", "u-2"), ("t-inj",))
    ]


async def test_tasks_hold_each_task_from_its_start_to_its_terminal_status():
    def started(task_id: str) -> TaskStartedMessage:
        return TaskStartedMessage(
            subtype="task_started",
            data={},
            task_id=task_id,
            description="d",
            uuid="u",
            session_id="s-1",
        )

    client = StubClient(
        False,
        [
            started("a"),
            started("b"),
            started("c"),
            TaskNotificationMessage(
                subtype="task_notification",
                data={},
                task_id="a",
                status="completed",
                output_file="",
                summary="",
                uuid="u",
                session_id="s-1",
            ),
            TaskUpdatedMessage(
                subtype="task_updated", data={}, task_id="b", patch={"status": "killed"}
            ),
            RESULT,
        ],
    )
    sdk_session = session(client)
    [m async for m in sdk_session.ask("hi")]
    assert sdk_session.tasks == {"c"}


async def test_the_result_reports_the_output_tokens_of_the_query():
    usage = {"input_tokens": 6, "output_tokens": 310}
    for reported, tokens in ((usage, 310), ({"input_tokens": 6}, 0), (None, None)):
        result = replace(RESULT, usage=reported)
        _, run = await session(StubClient(False, [TEXT, result])).text("hi")
        assert run.output_tokens == tokens


ACKNOWLEDGED = replace(RESULT, num_turns=0, total_cost_usd=0.0, result="", duration_api_ms=0)
INJECTED = [
    {"type": "assistant", "message": {"role": "assistant", "content": []}},
    {"type": "user", "message": {"role": "user", "content": []}},
]


class InjectionClient(StubClient):
    """`StubClient` that acknowledges a `shouldQuery: false` line and answers the injected lines.

    The owner line queues its echo and a zero-turn result, as the CLI does; the injected user
    dict queues the turn's text and its result.
    """

    def __init__(self):
        super().__init__(False, [])
        self.written: list[dict] = []

    async def query(self, prompt):
        """Records each written dict and queues the CLI's answer to it."""
        if isinstance(prompt, str):
            self.prompts.append(prompt)
            return
        async for message in prompt:
            self.written.append(message)
            if message.get("shouldQuery") is False:
                self.queue.put_nowait(UserMessage(content=message["message"]["content"]))
                self.queue.put_nowait(ACKNOWLEDGED)
            elif message["type"] == "user":
                self.queue.put_nowait(TEXT)
                self.queue.put_nowait(RESULT)


async def test_an_injected_ask_sends_the_owner_line_without_a_turn_and_waits_for_its_result():
    client = InjectionClient()
    sink = FakeRunSink()
    messages = [m async for m in session(client, sink).ask("Good morning.", INJECTED)]
    assert client.written[0] == {
        "type": "user",
        "message": {"role": "user", "content": "Good morning."},
        "parent_tool_use_id": None,
        "shouldQuery": False,
    }
    assert client.written[1:] == [
        {"type": "assistant", "message": {"model": "haiku", "role": "assistant", "content": []}},
        INJECTED[1],
    ]
    assert [type(m) for m in messages] == [AssistantText, RunResult]
    assert messages[-1] == RUN_RESULT
    assert [record.num_turns for record in sink.runs] == [0, 2]


async def test_an_ask_without_injected_lines_sends_the_prompt_as_one_query():
    client = StubClient(False, [TEXT, RESULT])
    messages = [m async for m in session(client).ask("Hello.")]
    assert client.prompts == ["Hello."]
    assert messages[-1] == RUN_RESULT


class SlowAckClient(InjectionClient):
    """`InjectionClient` that holds the acknowledgement of the owner line until `ack` is set."""

    def __init__(self):
        super().__init__()
        self.ack = asyncio.Event()

    async def query(self, prompt):
        """Records each written dict; the owner line's acknowledgement waits for `ack`."""
        if isinstance(prompt, str):
            self.prompts.append(prompt)
            return
        async for message in prompt:
            self.written.append(message)
            if message.get("shouldQuery") is False:
                asyncio.get_running_loop().create_task(self._acknowledge(message))
            elif message["type"] == "user":
                self.queue.put_nowait(TEXT)
                self.queue.put_nowait(RESULT)

    async def _acknowledge(self, message: dict):
        await self.ack.wait()
        self.queue.put_nowait(UserMessage(content=message["message"]["content"]))
        self.queue.put_nowait(ACKNOWLEDGED)


async def test_an_interrupt_before_the_acknowledgement_writes_no_injected_line_and_starts_no_turn():
    client = SlowAckClient()
    sdk_session = session(client)
    messages: list = []

    async def consume():
        messages.extend([m async for m in sdk_session.ask("Good morning.", INJECTED)])

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.01)
    stop = asyncio.create_task(sdk_session.interrupt())
    await asyncio.sleep(0.01)
    client.ack.set()
    await asyncio.wait_for(stop, 2)
    await asyncio.wait_for(task, 2)
    assert client.interrupts == 1
    assert [message.get("shouldQuery") for message in client.written] == [False]
    assert messages == []


class EchoingClient(InjectionClient):
    """`InjectionClient` that echoes the injected assistant call ahead of the turn's text."""

    async def query(self, prompt):
        """Records each written dict; the injected call comes back as an assistant message."""
        if isinstance(prompt, str):
            await super().query(prompt)
            return
        async for message in prompt:
            if message["type"] == "assistant":
                block = message["message"]["content"][0]
                self.queue.put_nowait(
                    AssistantMessage(
                        content=[ToolUseBlock(id=block["id"], name=block["name"], input={})],
                        model="claude-haiku-5-5",
                        session_id="s-1",
                        uuid="u-echo",
                    )
                )
            await super().query(_single(message))


async def _single(message: dict):
    yield message


async def test_the_point_skips_the_cli_echo_of_an_injected_call():
    injected = [
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": "t-inj", "name": "speak", "input": {}}],
            },
        },
        INJECTED[1],
    ]
    sdk_session = session(EchoingClient())
    [m async for m in sdk_session.ask("Good morning.", injected)]
    assert sdk_session.point is None
