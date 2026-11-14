import asyncio
import time

import pytest
from claude_agent_sdk import CLIConnectionError, ProcessError
from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import PRIME, UNHEARD, Responder
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AnswerUnit,
    ConversationEnded,
    ExchangeRecorded,
    FinalTranscript,
    HandoverState,
    Heard,
    HeardRun,
    Injection,
    Person,
    ResponderPort,
    Thought,
    ThoughtResolved,
    Token,
    Word,
)
from jarvis.memory import MemoryStore
from jarvis.sdk import rolling_handover
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_started import ToolStarted
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.sleep.core_pass import CorePass
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.brain.fakes import FakeTasks, make_task_tools, same_shape
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail, Hold, RunTool
from tests.fakes.held_events import take_held
from tests.fakes.owner import owner as named_owner
from tests.memory.samples import turn
from tests.personality.samples import memory as memory_op
from tests.personality.samples import rule
from tests.turns.fakes import FakePeople, drain, label

DENIS_PERSON = Person(
    person_id="owner", name="Denis", guest_number=None, created_ts=1.0, last_spoken_ts=None
)
GUEST_PERSON = Person(
    person_id="PN-1", name=None, guest_number=1, created_ts=2.0, last_spoken_ts=None
)

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)


def reply(*texts: str) -> list:
    return [*(TextDelta(text=text) for text in texts), RESULT]


def reply_at(tokens: int, *texts: str) -> list:
    return [*(TextDelta(text=text) for text in texts), result_at(tokens)]


def result_at(tokens: int) -> RunResult:
    return RESULT.model_copy(update={"context_tokens": tokens})


PRIMED = [TextDelta(text="ready"), RESULT]


class FakeThoughts:
    """`ThoughtPort` stand-in holding queued thoughts and recording every `take` and `put_back`."""

    def __init__(self, *thoughts: Thought):
        self.queued: list[Thought] = list(thoughts)
        self.taken: list[str] = []
        self.put_backs: list[list[Thought]] = []

    def take(self, conversation_id: str) -> list[Thought]:
        """Records the conversation, then returns and removes every queued thought."""
        self.taken.append(conversation_id)
        taken, self.queued = self.queued, []
        return taken

    def put_back(self, thoughts: list[Thought]):
        """Records the thoughts and returns them to the front of the queue."""
        self.put_backs.append(list(thoughts))
        self.queued = [*thoughts, *self.queued]

    def take_second(self, thought_id: str) -> Thought | None:
        """Returns no thought."""
        return None


def a_thought(
    thought_id: str = "R-1", level: str = "background", text: str = "Smith wrote it."
) -> Thought:
    return Thought(
        thought_id=thought_id,
        conversation_id="C-1",
        level=level,
        text=text,
        grounds=None if level == "background" else "the wiki, line 3",
        as_of_turn_id="T-0",
        fate="queued",
        created_ts=1.0,
    )


def user_turn(turn_id: str = "T-1", text: str = "How are you?"):
    return turn(turn_id, "C-1", time.time(), text, speaker="user", was_interrupted=False)


DENIS = "[Person: Denis]: "
SAID = "[Said aloud]: "


def asked(text: str = "How are you?", owner: str = "Denis") -> str:
    """Returns the mind's prompt for `owner`'s spoken `text`."""
    return f"[Context]: Channel: spoken.\n[Person: {owner}]: {text}"


class FakeSummarizer:
    """`ConversationSummarizer` stand-in that records each call and waits for `release`.

    Each call answers "summary <n>", or raises while `fail` is set.
    """

    def __init__(self):
        self.calls: list[tuple[str | None, list[str], str]] = []
        self.release = asyncio.Event()
        self.release.set()
        self.fail = False
        self.fail_times: int | None = None
        self.error: Exception = RuntimeError("summary pass failed")

    async def summarize(self, summary: str | None, lines: list[str], job_id: str) -> str:
        """Records the call and returns the numbered summary once released."""
        self.calls.append((summary, list(lines), job_id))
        await self.release.wait()
        failed = self.fail_times is None or len(self.calls) <= self.fail_times
        if self.fail and failed:
            raise self.error
        return f"summary {len(self.calls)}"


def windowed(config: JarvisConfig) -> JarvisConfig:
    responder = config.responder.model_copy(
        update={"carry_verbatim": 20, "handover_at": 100, "force_at": 200, "context_window": 1000}
    )
    return config.model_copy(update={"responder": responder})


async def until(condition):
    async with asyncio.timeout(2.0):
        while not condition():
            await asyncio.sleep(0.01)


class StubVoice:
    """`ClauseSpeakerPort` stand-in for responder tests that read the mind directly."""

    last_humour_types: list[str] = []

    def speak(self, units):
        """Refuses a call; the responder tests read the mind directly."""
        raise NotImplementedError


class FakeListening:
    """Listening gate stand-in that records the mute requests."""

    def __init__(self):
        self.requests: list[str] = []

    def request_mute(self, reason: str):
        """Records the requested mute."""
        self.requests.append(reason)

    def set_owner_muted(self, muted: bool):
        """Records the owner's switch."""


def make_responder(
    gateway,
    context,
    tasks,
    config,
    bus,
    memory,
    owner: str = "Denis",
    summarizer=None,
    listening: FakeListening | None = None,
    warm: bool = False,
    speakers: SpeakerRuns | None = None,
    thoughts=None,
):
    holder = []
    tools = JarvisTools(
        tasks,
        context,
        lambda: holder[0].origin,
        None,
        memory.memories,
        memory.turns,
        memory.embedder,
        None,
        lambda: holder[0].job_id,
        lambda name, args, result: holder[0].record_action(name, args, result),
        listening=listening,
        task_tools=make_task_tools(tasks, memory.turns, speakers=speakers),
    )
    cwd = config.paths.data_dir / "run" / "responder"
    summarizer = summarizer or FakeSummarizer()
    settings = config.responder.model_copy(update={"warm_at_start": warm})
    holder.append(
        Responder(
            gateway,
            context,
            tools,
            summarizer,
            HearingNotes(bus, config.audio.unsure_confidence),
            settings,
            [config.paths.wiki_dir],
            [],
            config.paths.data_dir / "run" / "policy" / "read.settings.json",
            bus,
            cwd,
            named_owner(owner),
            voice=StubVoice(),
            speakers=speakers,
            thoughts=thoughts,
        )
    )
    return holder[0]


@pytest.fixture
async def responder(
    gateway: FakeClaudeGateway,
    context: ContextAssembler,
    tasks: FakeTasks,
    config: JarvisConfig,
    bus: EventBus,
    memory: MemoryStore,
):
    responder = make_responder(gateway, context, tasks, config, bus, memory)
    yield responder
    await responder.close()


async def collect(stream) -> list[str]:
    return [chunk async for chunk in stream]


async def collect_mind(stream) -> list[str]:
    return [event.text async for event in stream]


def test_responder_satisfies_responder_port():
    names = [
        "anticipate",
        "withdraw",
        "mind",
        "inject",
        "steer",
        "heard_last",
        "interrupt",
        "connection_line",
    ]
    assert same_shape(Responder, ResponderPort, names)


async def test_options_match_the_responder_row(responder, gateway, config):
    gateway.script("responder")
    await responder.start()
    [options] = gateway.opens
    assert config.claude.roles["responder"] == "haiku"
    assert options["role"] == "responder"
    assert options["effort"] == "medium"
    assert options["thinking"] == "adaptive"
    assert options["auto_compact"] is False
    assert options["partial"] is True
    assert options["cwd"] == config.paths.data_dir / "run" / "responder"
    assert options["mcp_tools"] == [
        "start_task",
        "task_result",
        "message_task",
        "cancel_task",
        "relaunch_task",
        "answer_task",
        "task_status",
        "recall_deep",
        "remember",
    ]
    assert responder.job_id == options["job_id"]
    assert options["system_prompt"].parent == config.paths.data_dir / "run" / "responder"
    assert options["prompt_context"] is not None
    assert options["tools"] == ["Read", "Glob", "Grep"]
    assert options["read_roots"] == [config.paths.wiki_dir]
    assert options["cwd"].is_dir()


async def test_mind_streams_the_reply_from_the_user_text_alone(
    responder, gateway, memory, config
):
    [principle] = await memory.memories.apply(
        [rule("Stop when the content is done.")], "lessons", "S-1"
    )
    await CorePass(memory.memories, config.memory).run()
    gateway.script("responder", reply("I am ", "well."))
    await responder.start()
    chunks = await collect_mind(responder.mind(user_turn()))
    assert chunks == ["I am well."]
    [prompt] = gateway.sessions[0].prompts
    assert prompt == asked()
    assert responder.last_injected_ids == [principle]
    assert responder.origin == ("C-1", "T-1")
    assert responder.last_result == RESULT
    context = await gateway.opens[0]["prompt_context"]()
    assert context.startswith("[Context]: Now: ")


async def test_mind_yields_complete_sentences_and_drops_the_thinking(responder, gateway):
    gateway.script(
        "responder",
        [
            ThinkingStarted(),
            ThinkingDelta(text="Checking the task list.\n\n"),
            TextDelta(text="All "),
            TextDelta(text="quiet. "),
            TextDelta(text="Two"),
            TextDelta(text=" urns."),
            RESULT,
        ],
    )
    await responder.start()
    events = [event async for event in responder.mind(user_turn("T-1"))]
    assert events == [AnswerUnit(text="All quiet. "), AnswerUnit(text="Two urns.")]
    assert gateway.sessions[0].prompts == [asked()]


async def test_mind_sends_the_user_text(responder, gateway):
    gateway.script("responder", reply("Fine."))
    await responder.start()
    await collect_mind(responder.mind(user_turn()))
    assert gateway.sessions[0].prompts == [asked()]


async def test_mind_reads_the_runs_of_the_turns_speakers(
    gateway, context, tasks, config, bus, memory
):
    people = FakePeople([DENIS_PERSON, GUEST_PERSON])
    people.by_utterance["U-1"] = [
        label("Denis", 0.0, 0.85),
        label("Guest 1", 0.85, 2.0, person_id=None, band="unknown"),
    ]
    speakers = SpeakerRuns(people, named_owner())
    final = FinalTranscript(
        ts=2.0,
        utterance_id="U-1",
        text="shall we eat did you call her",
        raw_text="shall we eat did you call her",
        words=[
            Word(text=word, start_ts=0.3 * i, end_ts=0.3 * i + 0.1)
            for i, word in enumerate("shall we eat did you call her".split())
        ],
        tokens=[],
        corrections=[],
        t_start=0.0,
        t_end=2.0,
        mean_confidence=0.9,
    )
    speakers.heard(final)
    responder = make_responder(gateway, context, tasks, config, bus, memory, speakers=speakers)
    gateway.script("responder", reply("<|nothing|>"))
    await responder.start()
    last = user_turn("T-2", "did you call her").model_copy(update={"utterance_id": "U-1"})
    assert await collect_mind(responder.mind(last)) == ["<|nothing|>"]
    await responder.close()
    assert gateway.sessions[0].prompts == [
        "[Context]: Channel: spoken.\n"
        "[Context]: Present: Denis, Guest 1.\n"
        "[Context]: Speaker changed from Denis to Guest 1.\n"
        "[Context]: Identity: Denis known, Guest 1 unknown.\n"
        "[Person: Denis]: shall we eat\n"
        "[Guest 1]: did you call her"
    ]
    assert responder._handover.lines == [f"{DENIS}shall we eat", "[Guest 1]: did you call her"]


async def test_two_concurrent_minds_run_one_after_the_other(responder, gateway):
    gateway.script("responder", reply("a1 ", "a2 ", "a3"), reply("b1 ", "b2"))
    await responder.start()
    order: list[str] = []

    async def consume(turn_id: str):
        async for event in responder.mind(user_turn(turn_id)):
            if isinstance(event, AnswerUnit):
                order.append(event.text)

    await asyncio.gather(consume("T-1"), consume("T-2"))
    assert order == ["a1 a2 a3", "b1 b2"]


async def test_the_core_loads_once_and_a_recalled_memory_enters_the_session_once(
    responder, gateway, memory, config, bus
):
    [principle] = await memory.memories.apply(
        [rule("Stop when the content is done.")], "lessons", "S-1"
    )
    [reflection] = await memory.memories.apply(
        [memory_op("reflection", "Denis thinks in examples.")], "sleep_agent", "S-2"
    )
    await CorePass(memory.memories, config.memory).run()
    gateway.script("responder", reply("One."), reply("Two."))
    gateway.script("responder", reply("Three."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    first = responder.last_injected_ids
    await collect_mind(responder.mind(user_turn("T-2")))
    second = responder.last_injected_ids
    [options] = gateway.opens
    system = options["system_prompt"].read_text()
    assert system.count(f"[Core]: {principle}: Stop when the content is done.") == 1
    assert (first, second) == ([principle, reflection], [principle])
    bus.publish(
        ConversationEnded(ts=1.0, conversation_id="C-1", started_ts=0.0, ended_ts=1.0, n_turns=2)
    )
    await until(lambda: len(gateway.opens) == 2)
    await collect_mind(responder.mind(user_turn("T-3")))
    assert responder.last_injected_ids == [principle, reflection]


async def test_conversation_end_rotates_the_session(responder, gateway, bus):
    gateway.script("responder")
    gateway.script("responder", reply("Fresh."))
    await responder.start()
    bus.publish(
        ConversationEnded(ts=1.0, conversation_id="C-1", started_ts=0.0, ended_ts=1.0, n_turns=2)
    )
    async with asyncio.timeout(2.0):
        while len(gateway.opens) < 2:
            await asyncio.sleep(0.01)
    chunks = await collect_mind(responder.mind(user_turn()))
    assert len(gateway.opens) == 2
    assert gateway.sessions[0].closed
    assert chunks == ["Fresh."]
    assert gateway.sessions[1].prompts == [asked()]
    assert gateway.opens[0]["job_id"] != gateway.opens[1]["job_id"]
    assert "## This conversation so far" not in gateway.opens[1]["system_prompt"].read_text()


async def test_a_failed_rotation_opens_a_fresh_session_on_the_next_turn(responder, gateway, bus):
    gateway.script("responder")
    await responder.start()
    bus.publish(
        ConversationEnded(ts=1.0, conversation_id="C-1", started_ts=0.0, ended_ts=1.0, n_turns=2)
    )
    async with asyncio.timeout(2.0):
        while len(gateway.opens) < 2:
            await asyncio.sleep(0.01)
    gateway.script("responder", reply("Fresh."))
    chunks = await collect_mind(responder.mind(user_turn()))
    assert gateway.sessions[0].closed
    assert len(gateway.opens) == 3
    assert chunks == ["Fresh."]
    assert gateway.sessions[1].prompts == [asked()]


async def test_a_turn_refused_while_usage_is_spent_raises_the_gate_line(responder, gateway):
    line = "You've hit the Claude usage limit, Denis. I'll start again after 3:15am."
    gateway.available = False
    gateway.refusal = line
    with pytest.raises(UsagePausedError) as raised:
        await collect_mind(responder.mind(user_turn()))
    assert str(raised.value) == line


async def test_a_start_while_usage_is_spent_reports_the_usage_pause(responder, gateway):
    gateway.available = False
    assert await responder.start() == "usage_paused"
    assert responder._handover.session is None


async def test_a_turn_during_startup_opens_one_responder_session(responder, gateway):
    gateway.script("responder", reply("Fine."))
    opened = asyncio.Event()
    release = asyncio.Event()
    connect = responder._connect

    async def slow(summary, carried):
        opened.set()
        await release.wait()
        return await connect(summary, carried)

    responder._connect = slow
    starting = asyncio.create_task(responder.start())
    await opened.wait()
    turn = asyncio.create_task(collect_mind(responder.mind(user_turn())))
    await asyncio.sleep(0)
    release.set()
    assert await turn == ["Fine."]
    await starting
    assert len(gateway.opens) == 1
    assert responder._handover.session is not None
    assert responder.job_id == gateway.opens[0]["job_id"]


async def test_close_after_a_failed_connect_finishes(responder, gateway):
    with pytest.raises(IndexError):
        await responder.start()
    await responder.close()
    await responder.close()
    assert gateway.sessions == []


async def test_close_twice_closes_the_session(responder, gateway):
    gateway.script("responder")
    await responder.start()
    await responder.close()
    await responder.close()
    assert gateway.sessions[0].closed


async def test_interrupt_reaches_the_session(responder, gateway):
    gateway.script("responder", reply(*(f"w{i} " for i in range(10))))
    await responder.start()
    stream = responder.mind(user_turn())
    first = await anext(stream)
    await responder.interrupt()
    rest = await collect_mind(stream)
    assert first.text == "".join(f"w{i} " for i in range(10))
    assert rest == []
    assert gateway.sessions[0].interrupts == 1


async def test_an_error_result_without_text_raises_a_connection_trouble(responder, gateway):
    gateway.script("responder", [RESULT.model_copy(update={"is_error": True})])
    await responder.start()
    with pytest.raises(ConnectionTroubleError, match="ended without an answer"):
        await collect_mind(responder.mind(user_turn()))


async def test_a_connection_failure_at_startup_leaves_the_responder_ready(responder, gateway):
    original = gateway.open

    async def unreachable(*args, **kwargs):
        raise ConnectionTroubleError("connection dropped")

    gateway.open = unreachable
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    assert await responder.start() == "failed"
    logger.remove(sink)
    assert responder._handover.session is None
    assert any("Responder session stays closed" in warning for warning in warnings)
    gateway.open = original
    gateway.script("responder", reply("Fine."))
    assert await collect_mind(responder.mind(user_turn())) == ["Fine."]


async def test_a_connection_failure_mid_thinking_drops_the_session(responder, gateway):
    gateway.script(
        "responder", [ThinkingStarted(), Fail(ConnectionTroubleError("connection dropped"))]
    )
    gateway.script("responder", reply("Fresh."))
    await responder.start()
    with pytest.raises(ConnectionTroubleError):
        await collect_mind(responder.mind(user_turn()))
    assert gateway.sessions[0].closed
    assert responder._handover.session is None
    assert await collect_mind(responder.mind(user_turn())) == ["Fresh."]


async def test_a_connection_failure_mid_answer_keeps_the_spoken_sentence(responder, gateway):
    gateway.script(
        "responder", [TextDelta(text="One. "), Fail(ConnectionTroubleError("connection dropped"))]
    )
    gateway.script("responder", reply("Fresh."))
    await responder.start()
    stream = responder.mind(user_turn())
    spoken = []
    with pytest.raises(ConnectionTroubleError):
        async for event in stream:
            spoken.append(event.text)
    assert spoken == ["One. "]
    assert gateway.sessions[0].closed
    assert await collect_mind(responder.mind(user_turn())) == ["Fresh."]


async def test_an_interrupted_reply_without_text_ends_quietly(responder, gateway):
    gateway.script("responder", [ThinkingStarted(), *SETTLE * 300, *reply("Late.")])
    await responder.start()
    reading = asyncio.create_task(collect_mind(responder.mind(user_turn())))
    await until(lambda: gateway.sessions[0].prompts)
    await responder.interrupt()
    assert await reading == []


@pytest.mark.parametrize(
    "error",
    [CLIConnectionError("connection dropped"), ProcessError("process failed")],
)
async def test_inject_speaks_the_connection_line_when_the_open_fails(responder, gateway, error):
    async def unreachable(*args, **kwargs):
        raise error

    gateway.open = unreachable
    [line] = await collect_mind(responder.inject(TASK, "C-1"))
    assert line == "I'm having trouble reaching Claude, Denis. I'll try again in a moment."
    assert responder.connection_trouble


def test_connection_lines_rotate_and_name_the_owner(responder):
    lines = [responder.connection_line() for _ in range(3)]
    assert len(set(lines)) == 2 and lines[0] == lines[2]
    assert all("Denis" in line for line in lines)
    assert responder._handover.lines[-1] == f"{SAID}{lines[2]}"


TASK = Injection(
    kind="task", lines=["[Task]: finished: the Ellsberg page changed."], source_ref="K-1"
)


async def test_inject_tells_denis_through_the_same_session(responder, gateway):
    gateway.script("responder", reply("By the way, ", "the page changed."))
    await responder.start()
    assert await collect_mind(responder.inject(TASK, "C-1")) == ["By the way, the page changed."]
    assert gateway.sessions[0].prompts == ["[Task]: finished: the Ellsberg page changed."]
    assert await gateway.opens[0]["prompt_context"]() == ""
    assert responder._handover.lines == [
        "[Task]: finished: the Ellsberg page changed.",
        f"{SAID}By the way, the page changed.",
    ]


async def test_inject_yields_and_records_nothing_for_a_nothing_reply(responder, gateway, bus):
    gateway.script("responder", reply("<|nothing|>"))
    await responder.start()
    sub = bus.subscribe(ExchangeRecorded)
    assert await collect_mind(responder.inject(TASK, "C-1")) == []
    assert responder._handover.lines == ["[Task]: finished: the Ellsberg page changed."]
    await drain()
    assert responder.last_injected_ids == []
    assert not take_held(sub)


async def test_a_reply_publishes_its_exchange_with_the_actions_and_the_said_text(
    responder, gateway, bus, tasks
):
    tool = next(tool for tool in responder._tools.tools if tool.name == "start_task")
    start = RunTool(
        "start_task",
        tool.handler,
        {
            "said": "I'll look.",
            "question": "What is ambiguity aversion?",
            "done_when": "the question is answered",
            "effort": "low",
            "model": "sonnet",
        },
    )
    gateway.script(
        "responder",
        [
            TextDelta(text="I'll look. "),
            ToolStarted(name="start_task"),
            start,
            TextDelta(text="On it."),
            RESULT,
        ],
    )
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    assert await collect_mind(responder.mind(user_turn("T-1"))) == ["I'll look. ", "On it."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert (exchange.conversation_id, exchange.turn_id) == ("C-1", "T-1")
    assert exchange.lines[0:2] == ["[Context]: Channel: spoken.", f"{DENIS}How are you?"]
    action = next(line for line in exchange.lines if line.startswith("[Action]: start_task("))
    assert "What is ambiguity aversion?" in action
    assert "-> You are now working on this in the background" in action
    assert exchange.lines[-1] == f"{SAID}I'll look. On it."
    assert not any(line.startswith("[Style]") for line in exchange.lines)
    assert [record.started_by for record in tasks.records] == ["quick"]


async def test_steer_interrupts_the_running_reply_and_streams_the_repair_on_the_same_iterator(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [TextDelta(text="The paper is from 2021. "), TextDelta(text="It argues"), Hold()],
        reply("Actually, it is from 2019."),
    )
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    held = bus.subscribe(ExchangeRecorded)
    second = Injection(
        kind="second_thought", lines=["[Second thought]: it is from 2019."], source_ref="R-1"
    )
    stream = responder.mind(user_turn("T-1"))
    assert (await anext(stream)).text == "The paper is from 2021. "
    assert responder.generating
    assert await responder.steer(second)
    rest = await collect_mind(stream)
    assert rest == ["Actually, it is from 2019."]
    assert gateway.sessions[0].prompts[1] == "[Second thought]: it is from 2019."
    assert gateway.sessions[0].interrupts == 1
    assert not responder.generating
    assert responder.last_injected_ids[-1] == "R-1"
    await drain()
    assert not take_held(held)
    responder.heard("The paper is from 2021.")
    assert responder._handover.lines[1:] == [
        f"{SAID}The paper is from 2021.",
        "[Second thought]: it is from 2019.",
        f"{SAID}Actually, it is from 2019.",
    ]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert exchange.lines[-2:] == [
        f"{SAID}The paper is from 2021.",
        f"{SAID}Actually, it is from 2019.",
    ]


async def test_heard_last_replaces_the_last_said_aloud_line(responder, gateway):
    gateway.script("responder", reply("The paper is from 2021."))
    await responder.start()
    assert await collect_mind(responder.mind(user_turn("T-1"))) == ["The paper is from 2021."]
    assert responder._handover.lines[-1] == f"{SAID}The paper is from 2021."
    responder.heard_last("The paper is from")
    assert responder._handover.lines[-1] == f"{SAID}The paper is from"
    assert responder._last_said is None


async def test_heard_last_with_no_words_removes_the_line(responder, gateway):
    gateway.script("responder", reply("The paper is from 2021."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    responder.heard_last("")
    assert all(not line.startswith(SAID) for line in responder._handover.lines)
    assert responder._last_said is None


async def test_heard_last_without_a_query_does_nothing(responder):
    responder.heard_last("The paper is from")
    assert responder._handover.lines == []


async def test_two_thoughts_steer_one_after_the_other_and_merge_when_waiting_together(
    responder, gateway
):
    gateway.script(
        "responder",
        [TextDelta(text="One. "), Hold()],
        [TextDelta(text="Two. "), Hold()],
        reply("Three."),
    )
    await responder.start()
    stream = responder.mind(user_turn("T-1"))
    await anext(stream)
    for number in ("a", "b"):
        thought = Injection(
            kind="second_thought", lines=[f"[Second thought]: {number}."], source_ref=number
        )
        assert await responder.steer(thought)
        if number == "a":
            assert (await anext(stream)).text == "Two. "
    assert await collect_mind(stream) == ["Three."]
    assert gateway.sessions[0].prompts[1:] == ["[Second thought]: a.", "[Second thought]: b."]


async def test_steer_returns_false_while_nothing_runs(responder, gateway):
    gateway.script("responder")
    await responder.start()
    second = Injection(kind="second_thought", lines=["[Second thought]: x."], source_ref="R-1")
    assert not responder.generating
    assert not await responder.steer(second)
    assert gateway.sessions[0].interrupts == 0


async def test_a_barge_in_drops_a_pending_steer(responder, gateway):
    gateway.script("responder", [TextDelta(text="One. "), Hold()])
    await responder.start()
    stream = responder.mind(user_turn("T-1"))
    await anext(stream)
    second = Injection(kind="second_thought", lines=["[Second thought]: x."], source_ref="R-1")
    assert await responder.steer(second)
    await responder.interrupt()
    assert await collect_mind(stream) == []
    assert len(gateway.sessions[0].prompts) == 1


HELLO = Heard(
    runs=[
        HeardRun(
            person_id="owner",
            display="Denis",
            band="known",
            text="How are",
            start_ts=0.0,
            end_ts=1.0,
        )
    ]
)


async def test_an_early_reply_whose_words_cover_the_commit_is_adopted(responder, gateway):
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    assert not responder.generating
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are"), speech_end_ts=10.05)
    ) == ["Fine, thanks."]
    assert gateway.sessions[0].prompts == [
        "[Context]: Channel: spoken.\n[Context]: Identity: Denis known.\n[Person: Denis]: How are"
    ]
    assert responder.origin == ("C-1", "T-1")
    assert responder._tools.hold is None
    assert responder._handover.lines == [f"{DENIS}How are", f"{SAID}Fine, thanks."]
    assert responder.last_humour_types == []


async def test_an_early_reply_is_adopted_when_it_covers_the_speech(responder, gateway):
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "How are you, then?"), speech_end_ts=10.05)
    )
    assert chunks == ["Fine, thanks."]
    assert len(gateway.sessions[0].prompts) == 1
    assert responder._early is None


async def test_an_early_reply_is_dropped_when_speech_went_on(responder, gateway):
    gateway.script("responder", [TextDelta(text="Early. "), Hold()], reply("Fresh."))
    await responder.start()
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    chunks = await asyncio.wait_for(
        collect_mind(
            responder.mind(user_turn("T-1", "How are you, then?"), speech_end_ts=11.0)
        ),
        5,
    )
    assert chunks == ["Fresh."]
    assert len(gateway.sessions[0].prompts) == 2


@pytest.mark.parametrize(("speech_end_ts", "adopted"), [(10.12, True), (10.13, False)])
async def test_the_tolerance_bounds_adoption(responder, gateway, speech_end_ts, adopted):
    early = reply("Early. ") if adopted else [TextDelta(text="Early. "), Hold()]
    gateway.script("responder", early, reply("Fresh."))
    await responder.start()
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    chunks = await asyncio.wait_for(
        collect_mind(responder.mind(user_turn("T-1", "How are"), speech_end_ts=speech_end_ts)),
        5,
    )
    assert chunks == (["Early. "] if adopted else ["Fresh."])
    assert len(gateway.sessions[0].prompts) == (1 if adopted else 2)


async def test_an_early_reply_from_another_conversation_is_dropped(responder, gateway):
    gateway.script("responder", [TextDelta(text="Early. "), Hold()], reply("Fresh."))
    await responder.start()
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    responder._early.conversation_id = "C-0"
    chunks = await asyncio.wait_for(
        collect_mind(responder.mind(user_turn("T-1", "How are"), speech_end_ts=10.05)),
        5,
    )
    assert chunks == ["Fresh."]
    assert responder._early is None


async def test_an_early_reply_that_the_person_outspoke_is_withdrawn_and_marked_unheard(
    responder, gateway
):
    gateway.script("responder", [TextDelta(text="Fine. "), Hold()], reply("Two urns."))
    await responder.start()
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    longer = user_turn("T-1", "How are the urns")
    assert await collect_mind(responder.mind(longer, speech_end_ts=11.0)) == ["Two urns."]
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(
        "Before this message, the conversation went on:\n[Context]: The person"
    )
    assert prompt.endswith(asked("How are the urns"))
    assert gateway.sessions[0].interrupts == 1


async def test_a_tool_call_of_a_withdrawn_early_reply_stays_undone(responder, gateway, tasks):
    tool = next(tool for tool in responder._tools.tools if tool.name == "start_task")
    call = RunTool(
        "start_task", tool.handler, {"question": "q", "effort": "low", "model": "sonnet"}
    )
    gateway.script("responder", [call, RESULT])
    await responder.start()
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions and gateway.sessions[0].prompts)
    assert tasks.records == []
    responder.withdraw()
    await drain()
    assert tasks.records == []


async def test_a_withdrawn_early_reply_puts_its_thoughts_back(responder, gateway, context, bus):
    thought = a_thought()
    thoughts = FakeThoughts(thought)
    context._thoughts = thoughts
    responder._thoughts = thoughts
    gateway.script("responder", [TextDelta(text="Fine. "), Hold()], reply("Two urns."))
    await responder.start()
    absorbed = bus.subscribe(ThoughtResolved)
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    responder.withdraw()
    await drain()
    assert thoughts.queued == [thought]
    assert thoughts.put_backs == [[thought]]
    assert not take_held(absorbed)


async def test_an_adopted_early_reply_absorbs_its_thoughts(responder, gateway, context, bus):
    thought = a_thought()
    thoughts = FakeThoughts(thought)
    context._thoughts = thoughts
    responder._thoughts = thoughts
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    sub = bus.subscribe(ThoughtResolved)
    absorbed = aiter(sub)
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are"), speech_end_ts=10.05)
    ) == ["Fine, thanks."]
    event = await asyncio.wait_for(anext(absorbed), 1.0)
    assert (event.thought_id, event.fate, event.turn_id) == ("R-1", "absorbed", None)
    assert thoughts.put_backs == []
    await drain()
    assert not take_held(sub)


async def test_a_steered_early_reply_records_only_the_sentence_the_room_heard(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [TextDelta(text="The paper is from 2021. "), TextDelta(text="It argues"), Hold()],
        reply("<|nothing|>"),
    )
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    second = Injection(
        kind="second_thought", lines=["[Second thought]: it is from 2019."], source_ref="R-1"
    )
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    stream = responder.mind(user_turn("T-1", "How are"), speech_end_ts=10.05)
    assert (await anext(stream)).text == "The paper is from 2021. "
    assert await responder.steer(second)
    assert await collect_mind(stream) == ["<|nothing|>"]
    assert gateway.sessions[0].prompts[1] == "[Second thought]: it is from 2019."
    responder.heard("The paper is from 2021.")
    assert responder._handover.lines == [
        f"{DENIS}How are",
        f"{SAID}The paper is from 2021.",
        "[Second thought]: it is from 2019.",
    ]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert [line for line in exchange.lines if line.startswith(SAID)] == [
        f"{SAID}The paper is from 2021."
    ]


async def test_a_queued_thought_rides_with_an_injection_and_is_absorbed(
    responder, gateway, context, bus
):
    thought = a_thought()
    thoughts = FakeThoughts(thought)
    context._thoughts = thoughts
    responder._thoughts = thoughts
    gateway.script("responder", reply("Noted."))
    await responder.start()
    absorbed = aiter(bus.subscribe(ThoughtResolved))
    assert await collect_mind(responder.inject(TASK, "C-1")) == ["Noted."]
    context_text = await gateway.opens[0]["prompt_context"]()
    assert "[Background thought]: Smith wrote it." in context_text
    event = await asyncio.wait_for(anext(absorbed), 1.0)
    assert (event.thought_id, event.fate) == ("R-1", "absorbed")
    assert thoughts.taken == ["C-1"]


async def test_an_injection_before_any_turn_binds_its_conversation(responder, gateway, bus):
    gateway.script("responder", reply("Noted."))
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    assert await collect_mind(responder.inject(TASK, "C-9")) == ["Noted."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert (exchange.conversation_id, exchange.turn_id) == ("C-9", "K-1")
    assert responder.origin == ("C-9", None)


async def test_a_restored_conversation_takes_its_queued_thoughts_at_the_pause(
    responder, gateway, context, bus
):
    thought = a_thought(level="second", text="it is from 2019.")
    thoughts = FakeThoughts(thought)
    context._thoughts = thoughts
    responder._thoughts = thoughts
    responder.restore(HandoverState(summary=None, lines=[], pending=[]), "C-1")
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    absorbed = aiter(bus.subscribe(ThoughtResolved))
    responder.anticipate(HELLO, audio_end_ts=10.0)
    await until(lambda: gateway.sessions[0].prompts)
    assert thoughts.taken == ["C-1"]
    context_text = await gateway.opens[0]["prompt_context"]()
    assert "[Second thought]: it is from 2019 (from the wiki, line 3)." in context_text
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are"), speech_end_ts=10.05)
    ) == ["Fine, thanks."]
    event = await asyncio.wait_for(anext(absorbed), 1.0)
    assert (event.thought_id, event.fate) == ("R-1", "absorbed")


async def test_a_garbled_turn_meets_the_repair_rule_and_reaches_haiku_as_heard(responder, gateway):
    repair = "I didn't quite catch that; could you say the part about the urns again?"
    gateway.script("responder", reply(repair))
    await responder.start()
    garbled = "so the the night in uncertain tea urns what how"
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    chunks = await collect_mind(responder.mind(user_turn("T-3", garbled)))
    logger.remove(sink)
    system = gateway.opens[0]["system_prompt"].read_text()
    hearing = " ".join(system.split("## Hearing\n", 1)[1].split("\n## ", 1)[0].split())
    assert '"I didn\'t quite catch that"' in hearing
    assert '"you said what about' in hearing
    assert gateway.sessions[0].prompts == [asked(garbled)]
    assert "".join(chunks) == repair
    assert warnings == []


async def test_remember_during_a_turn_saves_under_the_session_job_id(responder, gateway, memory):
    gateway.script("responder", reply("I'll remember that."))
    await responder.start()
    await memory.conversations.open("C-1", time.time() - 60)
    user = user_turn("T-1", "Remember that I prefer the answer first.")
    await memory.turns.append(user)
    await collect_mind(responder.mind(user))
    remember = next(tool for tool in responder._tools.tools if tool.name == "remember")
    await remember.handler({"about": "preference"})
    [note] = await memory.memories.by_kind(["note"])
    assert note.attrs["quote"] == "Remember that I prefer the answer first."
    assert (note.attrs["turn_id"], note.attrs["conversation_id"]) == ("T-1", "C-1")
    runs = await memory.database.run(
        lambda connection: connection.execute("SELECT run_id FROM memories").fetchall()
    )
    assert [row["run_id"] for row in runs] == [responder.job_id]


LONG = "Tell me everything about ambiguity aversion and the Ellsberg urns."
ELLSBERG = "What about the Ellsberg paper?"


@pytest.fixture
async def rolling(gateway, context, tasks, config, bus, memory, monkeypatch):
    monkeypatch.setattr(rolling_handover, "BACKOFF_S", 0.0)
    summarizer = FakeSummarizer()
    window = windowed(config)
    responder = make_responder(gateway, context, tasks, window, bus, memory, summarizer=summarizer)
    yield responder, summarizer
    await responder.close()


def conversation_section(options: dict) -> str:
    return options["system_prompt"].read_text().split("## This conversation so far\n", 1)[1]


async def test_a_reply_below_handover_at_reports_its_context_and_keeps_the_session(
    rolling, gateway
):
    responder, summarizer = rolling
    gateway.script("responder", reply_at(99, "Fine."))
    await responder.start()
    await collect_mind(responder.mind(user_turn()))
    await drain()
    assert responder.context_tokens == 99
    assert len(gateway.opens) == 1
    assert summarizer.calls == []


async def test_the_reported_context_hands_over_to_a_seeded_session_and_the_cycle_repeats(
    rolling, gateway
):
    responder, summarizer = rolling
    gateway.script("responder", reply_at(50, "Fine."), reply_at(150, "Two urns."))
    gateway.script(
        "responder", PRIMED, reply_at(60, "Three colours."), reply_at(150, "Red and black.")
    )
    gateway.script("responder", PRIMED)
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1")))
    await collect_mind(responder.mind(user_turn("T-2", ELLSBERG)))
    await until(lambda: responder.job_id == gateway.opens[-1]["job_id"] != first)
    assert summarizer.calls == [(None, [f"{DENIS}How are you?", f"{SAID}Fine."], first)]
    assert conversation_section(gateway.opens[1]) == (
        "You are in the middle of a conversation; the next message continues it.\n"
        "Earlier, in summary:\nsummary 1\n"
        f"Most recently, word for word:\n{DENIS}What about the Ellsberg paper?\n"
        f"{SAID}Two urns.\n"
    )
    assert gateway.sessions[1].prompts == [PRIME]
    await until(lambda: gateway.sessions[0].closed)
    chunks = await collect_mind(responder.mind(user_turn("T-3", "And the colours?")))
    assert chunks == ["Three colours."]
    assert gateway.sessions[1].prompts[1] == asked("And the colours?")
    assert responder.context_tokens == 60
    second = responder.job_id
    await collect_mind(responder.mind(user_turn("T-4", "Which is riskier?")))
    await until(lambda: len(gateway.opens) == 3 and responder.job_id != second)
    assert summarizer.calls[1] == (
        "summary 1",
        [
            f"{DENIS}What about the Ellsberg paper?",
            f"{SAID}Two urns.",
            f"{DENIS}And the colours?",
            f"{SAID}Three colours.",
        ],
        second,
    )
    assert "Earlier, in summary:\nsummary 2\n" in conversation_section(gateway.opens[2])


async def test_the_swap_waits_for_the_reply_in_progress_and_catches_up_on_it(rolling, gateway):
    responder, summarizer = rolling
    gateway.script(
        "responder",
        reply_at(50, "Fine."),
        reply_at(150, "Two urns."),
        reply_at(160, "w0 ", "w1 ", "w2"),
    )
    gateway.script("responder", PRIMED, reply("Done."))
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1")))
    summarizer.release.clear()
    await collect_mind(responder.mind(user_turn("T-2", ELLSBERG)))
    stream = responder.mind(user_turn("T-3", "Go on."))
    head = await anext(stream)
    summarizer.release.set()
    await until(lambda: len(gateway.sessions) == 2 and gateway.sessions[1].prompts == [PRIME])
    await drain()
    assert responder.job_id == first
    assert not gateway.sessions[0].closed
    rest = await collect_mind(stream)
    assert [head.text, *rest] == ["w0 w1 w2"]
    assert gateway.sessions[0].interrupts == 0
    await until(lambda: responder.job_id == gateway.opens[1]["job_id"])
    assert await collect_mind(responder.mind(user_turn("T-4", "And then?"))) == ["Done."]
    assert gateway.sessions[1].prompts[1] == (
        f"Before this message, the conversation went on:\n{DENIS}Go on.\n{SAID}w0 w1 w2\n\n"
        + asked("And then?")
    )


async def test_a_late_handover_gives_way_to_a_forced_one_without_a_summary(rolling, gateway):
    responder, summarizer = rolling
    gateway.script("responder", reply_at(150, "Fine."), reply_at(250, "Two urns."))
    gateway.script("responder", PRIMED, reply("Done."))
    summarizer.release.clear()
    await responder.start()
    first = responder.job_id
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    await collect_mind(responder.mind(user_turn("T-1", LONG)))
    await collect_mind(responder.mind(user_turn("T-2", ELLSBERG)))
    await until(lambda: len(gateway.opens) == 2 and responder.job_id != first)
    logger.remove(sink)
    assert summarizer.calls == [(None, [f"{DENIS}{LONG}"], first)]
    assert conversation_section(gateway.opens[1]) == (
        "You are in the middle of a conversation; the next message continues it.\n"
        f"Most recently, word for word:\n{DENIS}What about the Ellsberg paper?\n"
        f"{SAID}Two urns.\n"
    )
    assert any(
        "carries 2 lines and leaves 2 earlier lines unsummarised" in line for line in warnings
    )
    assert await collect_mind(responder.mind(user_turn("T-3", "Go on."))) == ["Done."]


async def test_a_failed_handover_keeps_the_session_and_stops_after_its_retries(
    rolling, gateway
):
    responder, summarizer = rolling
    summarizer.fail = True
    gateway.script(
        "responder",
        reply_at(150, "Fine."),
        reply_at(180, "Still here."),
        reply_at(250, "Two urns."),
    )
    gateway.script("responder", PRIMED)
    await responder.start()
    first = responder.job_id
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    await collect_mind(responder.mind(user_turn("T-1", LONG)))
    await until(lambda: len(errors) == 3)
    await collect_mind(responder.mind(user_turn("T-2")))
    await drain()
    logger.remove(sink)
    assert responder.job_id == first
    assert len(gateway.opens) == 1
    assert len(summarizer.calls) == 3
    assert all("handover" in error and "failed" in error for error in errors)
    await collect_mind(responder.mind(user_turn("T-3", ELLSBERG)))
    await until(lambda: len(gateway.opens) == 2 and responder.job_id == gateway.opens[1]["job_id"])
    assert len(summarizer.calls) == 3
    assert "Earlier, in summary" not in conversation_section(gateway.opens[1])


async def test_a_handover_summary_fails_twice_then_the_third_attempt_swaps(rolling, gateway):
    responder, summarizer = rolling
    summarizer.fail = True
    summarizer.fail_times = 2
    gateway.script("responder", reply_at(150, "Fine."))
    gateway.script("responder", PRIMED)
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1", LONG)))
    await until(lambda: responder.job_id != first)
    assert len(summarizer.calls) == 3
    assert len(gateway.opens) == 2
    assert gateway.sessions[0].closed


async def test_a_failing_prime_keeps_the_live_session_and_retries(rolling, gateway):
    responder, summarizer = rolling
    gateway.script("responder", reply_at(150, "Fine."))
    gateway.script("responder", [Fail(ConnectionTroubleError("connection dropped"))])
    gateway.script("responder", [Fail(ConnectionTroubleError("connection dropped"))])
    gateway.script("responder", PRIMED, reply("Done."))
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1", LONG)))
    await until(lambda: responder.job_id != first)
    assert len(summarizer.calls) == 3
    assert len(gateway.opens) == 4
    assert gateway.sessions[1].closed and gateway.sessions[2].closed
    assert gateway.sessions[0].closed
    assert await collect_mind(responder.mind(user_turn("T-2"))) == ["Done."]


async def test_a_connection_failure_in_a_handover_keeps_the_session(rolling, gateway):
    responder, summarizer = rolling
    summarizer.fail = True
    summarizer.error = ConnectionTroubleError("connection dropped")
    gateway.script("responder", reply_at(150, "Fine."))
    await responder.start()
    first = responder.job_id
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    await collect_mind(responder.mind(user_turn("T-1", LONG)))
    await until(lambda: len(summarizer.calls) == 3)
    logger.remove(sink)
    assert responder.job_id == first
    assert len(gateway.opens) == 1
    assert len(summarizer.calls) == 3
    assert any("handover" in warning and "connection" in warning for warning in warnings)


def final_transcript(text: str, unsure: dict[str, float]) -> FinalTranscript:
    tokens = [
        Token(text=f" {word}", start_ts=0.0, end_ts=0.1, confidence=unsure.get(word, 0.95))
        for word in text.split()
    ]
    words = [
        Word(
            text=word,
            start_ts=0.0,
            end_ts=0.1,
            confidence=unsure.get(word, 0.95),
        )
        for word in text.split()
    ]
    return FinalTranscript(
        ts=0.0,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=words,
        tokens=tokens,
        corrections=[],
        t_start=0.0,
        t_end=1.0,
        mean_confidence=0.9,
    )
SETTLE = [ThinkingDelta(text="")] * 30


async def test_start_warms_the_session_with_one_query_and_logs_its_cost(
    gateway, context, tasks, config, bus, memory
):
    gateway.script("responder", reply("ready."), reply("Fine."))
    warmed = make_responder(gateway, context, tasks, config, bus, memory, warm=True)
    logs: list[str] = []
    sink = logger.add(lambda message: logs.append(message.record["message"]), level="INFO")
    await warmed.start()
    logger.remove(sink)
    assert gateway.sessions[0].prompts == ["Reply with the single word: ready."]
    assert any("Responder warm-up cost" in line for line in logs)
    assert await collect_mind(warmed.mind(user_turn())) == ["Fine."]
    await warmed.close()


async def test_an_easy_turn_without_thinking_opens_no_narrator(responder, gateway):
    gateway.script("responder", reply("Hello, Denis."))
    await responder.start()
    assert await collect_mind(responder.mind(user_turn())) == ["Hello, Denis."]
    assert [o["role"] for o in gateway.opens] == ["responder"]


async def test_a_greeting_runs_the_mind_and_an_empty_answer_adds_nothing(
    responder, gateway
):
    gateway.script("responder", reply(), reply("Two urns."))
    await responder.start()
    chunks = await collect_mind(responder.mind(user_turn("T-1", "hello Jarvis")))
    assert chunks == []
    assert responder.origin == ("C-1", "T-1")
    mind = gateway.sessions[0]
    assert mind.prompts == [asked("hello Jarvis")]
    assert await collect_mind(responder.mind(user_turn("T-2", ELLSBERG))) == [
        "Two urns."
    ]
    assert mind.prompts[1] == asked(ELLSBERG)


async def test_a_remark_for_someone_else_runs_the_mind_and_calls_mute(
    gateway, context, tasks, config, bus, memory
):
    listening = FakeListening()
    responder = make_responder(
        gateway, context, tasks, config, bus, memory, listening=listening
    )
    mute = next(tool for tool in responder._tools.tools if tool.name == "mute")
    gateway.script(
        "responder",
        [RunTool("mcp__jarvis__mute", mute.handler), RESULT],
    )
    await responder.start()
    chunks = await collect_mind(responder.mind(user_turn("T-1", "that wasn't for you")))
    await responder.close()
    assert chunks == []
    assert listening.requests == ["said_for_else"]
    assert gateway.sessions[0].prompts == [asked("that wasn't for you")]


async def test_the_spoken_record_survives_a_handover(rolling, gateway, memory):
    responder, summarizer = rolling
    now = time.time()
    await memory.conversations.open("C-1", now - 600)
    await memory.turns.append(
        turn(
            "T-prev",
            "C-1",
            now - 30,
            "Two urns, as it was said.",
            speaker="assistant",
            bridge_text="Right,",
        )
    )
    gateway.script("responder", reply_at(150, "Fine."))
    gateway.script("responder", PRIMED, reply("Done."))
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1", "Next?")))
    await until(lambda: responder.job_id != first)
    await collect_mind(responder.mind(user_turn("T-2", "And then?")))
    context = await gateway.opens[-1]["prompt_context"]()
    assert context.startswith(f"{SAID}Right, Two urns, as it was said.\n")


async def test_the_owner_words_are_the_whole_mind_prompt(responder, gateway):
    gateway.script("responder", reply("Two urns."))
    await responder.start()
    chunks = await collect_mind(responder.mind(user_turn("T-1", ELLSBERG)))
    assert chunks == ["Two urns."]
    assert gateway.sessions[0].prompts == [asked(ELLSBERG)]


async def test_a_nothing_answer_joins_the_lines_as_nothing(responder, gateway):
    gateway.script("responder", reply("<|nothing|>"))
    await responder.start()
    assert await collect_mind(responder.mind(user_turn())) == ["<|nothing|>"]
    assert responder._handover.lines == [f"{DENIS}How are you?"]


async def test_words_heard_poorly_join_the_context(responder, gateway, bus):
    gateway.script("responder", reply("Yes, clearly."))
    await responder.start()
    notes = responder._hearing
    listening = asyncio.create_task(notes.run())
    await asyncio.sleep(0)
    text = "Oh this is transcriptsage now. Can you hear me?"
    bus.publish(final_transcript(text, {"transcriptsage": 0.3}))
    await drain()
    spoken = user_turn("T-1", text).model_copy(update={"utterance_id": "U-1"})
    await collect_mind(responder.mind(spoken))
    listening.cancel()
    context = gateway.opens[0]["prompt_context"]
    assert (await context()).endswith('\n[Hearing]: heard poorly: "transcriptsage"')


async def test_a_second_thought_exchange_carries_the_cut_line(responder, gateway, bus):
    gateway.script("responder", reply("Noted."))
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    cut = (
        "[Context]: Your speech stopped at this thought, at the end of a sentence; the rest of "
        "that answer went unheard."
    )
    injection = Injection(
        kind="second_thought",
        lines=["[Second thought]: it is from 2019.", cut],
        source_ref="R-1",
    )
    assert await collect_mind(responder.inject(injection, "C-1")) == ["Noted."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert cut in exchange.lines
    assert all(not line.startswith("[Second thought]") for line in exchange.lines)


async def test_a_second_thought_without_a_cut_carries_no_context(responder, gateway, bus):
    gateway.script("responder", reply("Noted."))
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    injection = Injection(
        kind="second_thought", lines=["[Second thought]: it is from 2019."], source_ref="R-1"
    )
    assert await collect_mind(responder.inject(injection, "C-1")) == ["Noted."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert exchange.lines == [f"{SAID}Noted."]


def second_thought(name: str) -> Injection:
    return Injection(
        kind="second_thought", lines=[f"[Second thought]: {name}."], source_ref=f"R-{name}"
    )


async def test_an_unadopted_early_reply_reads_not_generating_and_refuses_a_steer(
    responder, gateway
):
    gateway.script("responder", [TextDelta(text="One."), Hold()])
    await responder.start()
    responder.anticipate(HELLO, 10.0)
    await until(lambda: gateway.sessions[0].prompts)
    assert responder.generating is False
    assert await responder.steer(second_thought("a")) is False


async def test_a_withdrawn_early_reply_reads_generating_until_it_drains(responder, gateway):
    gateway.script("responder", [TextDelta(text="One."), Hold()])
    await responder.start()
    responder.anticipate(HELLO, 10.0)
    await until(lambda: gateway.sessions[0].prompts)
    responder.withdraw()
    stopping = list(responder._stopping)
    assert responder.generating is True
    await until(lambda: gateway.sessions[0].interrupts == 1)
    await asyncio.wait_for(asyncio.gather(*stopping), 2.0)
    assert responder.generating is False


async def test_a_live_reply_reads_not_generating_while_a_newer_early_reply_waits(
    responder, gateway
):
    gateway.script("responder", [TextDelta(text="One. "), Hold()], reply("Two."))
    await responder.start()
    stream = responder.mind(user_turn("T-1"))
    assert (await anext(stream)).text == "One. "
    assert responder.generating is True
    responder.anticipate(HELLO, 10.0)
    assert responder.generating is False
    assert await responder.steer(second_thought("a")) is False
    await responder.interrupt()
    assert await collect_mind(stream) == []


async def test_a_draining_withdrawn_reply_reads_not_generating_while_a_newer_one_waits(
    responder, gateway
):
    gateway.script("responder", [TextDelta(text="One."), Hold()], reply("Two."))
    await responder.start()
    responder.anticipate(HELLO, 10.0)
    await until(lambda: gateway.sessions[0].prompts)
    responder.anticipate(HELLO, 11.0)
    assert responder.generating is False
    assert await responder.steer(second_thought("a")) is False


async def test_a_steer_drops_the_sentences_an_adopted_early_reply_queued(responder, gateway):
    gateway.script(
        "responder",
        [TextDelta(text="One. "), TextDelta(text="Two. "), Hold()],
        [TextDelta(text="Three."), RESULT],
    )
    await responder.start()
    responder.anticipate(HELLO, 10.0)
    await until(lambda: gateway.sessions[0].prompts)
    await drain()
    stream = responder.mind(user_turn("T-1", "How are"), speech_end_ts=10.0)
    read = [(await anext(stream)).text]
    assert await responder.steer(second_thought("a"))
    read += await collect_mind(stream)
    assert read == ["One. ", "Three."]


async def test_heard_sets_two_cut_queries_in_order(responder, gateway, bus):
    gateway.script(
        "responder",
        [TextDelta(text="First. "), Hold()],
        [TextDelta(text="Second. "), Hold()],
        reply("Third."),
    )
    await responder.start()
    sub = bus.subscribe(ExchangeRecorded)
    exchanges = aiter(sub)
    stream = responder.mind(user_turn("T-1"))
    assert (await anext(stream)).text == "First. "
    assert await responder.steer(second_thought("a"))
    assert (await anext(stream)).text == "Second. "
    assert await responder.steer(second_thought("b"))
    assert await collect_mind(stream) == ["Third."]
    await drain()
    assert not take_held(sub)
    responder.heard("Fir")
    responder.heard("Sec")
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert exchange.lines[-3:] == [f"{SAID}Fir", f"{SAID}Sec", f"{SAID}Third."]
    assert responder.snapshot().lines == [
        f"{DENIS}How are you?",
        f"{SAID}Fir",
        "[Second thought]: a.",
        f"{SAID}Sec",
        "[Second thought]: b.",
        f"{SAID}Third.",
    ]


async def test_a_cut_query_that_said_nothing_publishes_after_heard(responder, gateway, bus):
    gateway.script("responder", [Hold()], reply("Fresh."))
    await responder.start()
    sub = bus.subscribe(ExchangeRecorded)
    reading = asyncio.create_task(collect_mind(responder.mind(user_turn("T-1"))))
    await until(lambda: gateway.sessions[0].prompts)
    assert await responder.steer(second_thought("a"))
    assert await asyncio.wait_for(reading, 2.0) == ["Fresh."]
    await drain()
    assert not take_held(sub)
    responder.heard("")
    await drain()
    [exchange] = take_held(sub)
    assert [line for line in exchange.lines if line.startswith(SAID)] == [f"{SAID}Fresh."]


async def test_a_withdrawn_streaming_early_reply_stays_out_of_the_conversation(
    responder, gateway
):
    gateway.script("responder", [TextDelta(text="Early. "), Hold()], reply("Fine."))
    await responder.start()
    responder.anticipate(HELLO, 10.0)
    await until(lambda: gateway.sessions[0].prompts)
    await drain()
    responder.withdraw()
    assert await collect_mind(responder.mind(user_turn("T-1"))) == ["Fine."]
    assert responder.snapshot().lines == [f"{DENIS}How are you?", f"{SAID}Fine."]
    assert gateway.sessions[0].prompts[1] == (
        f"Before this message, the conversation went on:\n{UNHEARD}\n\n{asked()}"
    )


async def test_an_interrupt_with_nothing_running_leaves_the_next_reply_whole(
    responder, gateway
):
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    await responder.interrupt()
    assert await collect_mind(responder.mind(user_turn())) == ["Fine, thanks."]


async def test_record_action_with_nothing_running_records_nothing(responder, gateway, bus):
    gateway.script("responder", reply("Fine."))
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    responder.record_action("x", {}, "y")
    assert await collect_mind(responder.mind(user_turn())) == ["Fine."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert not any(line.startswith("[Action]") for line in exchange.lines)
