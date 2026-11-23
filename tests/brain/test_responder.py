import asyncio
import time

import pytest
from claude_agent_sdk import CLIConnectionError, ProcessError
from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import LISTENING, PRIME, Responder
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
    MindActivity,
    Person,
    Thought,
    ThoughtResolved,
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
from jarvis.turns.riders import Rider, Riders
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.brain.fakes import FakeTasks, make_task_tools
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import AfterAppend, Fail, Hold, RunTool
from tests.fakes.held_events import take_held
from tests.fakes.owner import owner as named_owner
from tests.memory.samples import turn
from tests.personality.samples import memory as memory_op
from tests.personality.samples import rule
from tests.turns.fakes import FakePeople, drain, label

ALEX_PERSON = Person(
    person_id="owner", name="Alex", guest_number=None, created_ts=1.0, last_spoken_ts=None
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


def user_turn(turn_id: str = "T-1", text: str = "How are you?", utterance_id: str | None = None):
    return turn(
        turn_id,
        "C-1",
        time.time(),
        text,
        speaker="user",
        was_interrupted=False,
        utterance_id=utterance_id,
    )


ALEX = "[Person: Alex]: "
SAID = "[Said aloud]: "


def asked(text: str = "How are you?", owner: str = "Alex") -> str:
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
    owner: str = "Alex",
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


async def test_mind_reads_the_runs_of_the_turns_speakers(
    gateway, context, tasks, config, bus, memory
):
    people = FakePeople([ALEX_PERSON, GUEST_PERSON])
    people.by_utterance["U-1"] = [
        label("Alex", 0.0, 0.85),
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
        "[Context]: Present: Alex, Guest 1.\n"
        "[Context]: Speaker changed from Alex to Guest 1.\n"
        "[Context]: Identity: Alex known, Guest 1 unknown.\n"
        "[Person: Alex]: shall we eat\n"
        "[Guest 1]: did you call her"
    ]
    assert responder._handover.lines == [f"{ALEX}shall we eat", "[Guest 1]: did you call her"]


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
        [memory_op("reflection", "Alex thinks in examples.")], "sleep_agent", "S-2"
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
    line = "You've hit the Claude usage limit, Alex. I'll start again after 3:15am."
    gateway.available = False
    gateway.refusal = line
    with pytest.raises(UsagePausedError) as raised:
        await collect_mind(responder.mind(user_turn()))
    assert str(raised.value) == line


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


@pytest.mark.parametrize(
    "error",
    [CLIConnectionError("connection dropped"), ProcessError("process failed")],
)
async def test_inject_speaks_the_connection_line_when_the_open_fails(responder, gateway, error):
    async def unreachable(*args, **kwargs):
        raise error

    gateway.open = unreachable
    [line] = await collect_mind(responder.inject(TASK, "C-1"))
    assert line == "I'm having trouble reaching Claude, Alex. I'll try again in a moment."
    assert responder.connection_trouble


TASK = Injection(
    kind="task", lines=["[Task]: finished: the Ellsberg page changed."], source_ref="K-1"
)


async def test_inject_tells_alex_through_the_same_session(responder, gateway):
    gateway.script("responder", reply("By the way, ", "the page changed."))
    await responder.start()
    assert await collect_mind(responder.inject(TASK, "C-1")) == ["By the way, the page changed."]
    assert gateway.sessions[0].prompts == ["[Task]: finished: the Ellsberg page changed."]
    assert await gateway.opens[0]["prompt_context"]() == ""
    assert responder._handover.lines == [
        "[Task]: finished: the Ellsberg page changed.",
        f"{SAID}By the way, the page changed.",
    ]


async def test_answering_names_the_turn_of_mind_and_none_during_an_injection(responder, gateway):
    gateway.script("responder", reply("Hello."), reply("By the way, ", "the page changed."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    assert responder.answering == "T-1"
    await collect_mind(responder.inject(TASK, "C-1"))
    assert responder.answering is None


async def test_a_reply_carrying_a_worker_result_answers_none(responder, gateway):
    gateway.script("responder", reply("Done, and the page changed."))
    riders = Riders()
    responder._riders = riders
    riders.offer(Rider(key="Q-1", injection=TASK), lambda: None, lambda: None)
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))

    assert responder.answering is None


async def test_a_steered_reply_answers_none(responder, gateway):
    gateway.script(
        "responder",
        [TextDelta(text="The paper is from 2021. "), Hold()],
        reply("Actually, it is from 2019."),
    )
    await responder.start()
    second = Injection(kind="second_thought", lines=["[Second thought]: 2019."], source_ref="R-1")
    stream = responder.mind(user_turn("T-1"))
    await anext(stream)
    assert responder.answering == "T-1"
    assert await responder.steer(second)
    await collect_mind(stream)

    assert responder.answering is None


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
    assert exchange.lines[0:2] == ["[Context]: Channel: spoken.", f"{ALEX}How are you?"]
    action = next(line for line in exchange.lines if line.startswith("[Action]: start_task("))
    assert "What is ambiguity aversion?" in action
    assert "-> Started (" in action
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


def heard_run(text: str, start: float = 0.0, end: float = 1.0) -> Heard:
    return Heard(
        runs=[
            HeardRun(
                person_id="owner",
                display="Alex",
                band="known",
                text=text,
                start_ts=start,
                end_ts=end,
            )
        ]
    )


def listen(responder, text: str = "How are", audio_end_ts: float = 10.0, on_act=lambda: None):
    return responder.listen(heard_run(text), "U-1", audio_end_ts, on_act)


async def test_a_piece_opens_a_listening_reply_and_the_commit_releases_it(responder, gateway):
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    assert not responder.generating
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.05)
    ) == ["Fine, thanks."]
    assert started.state == "live"
    assert gateway.sessions[0].prompts == [
        "[Context]: Channel: spoken.\n[Context]: Identity: Alex known.\n[Person: Alex]: How are"
    ]
    assert responder.origin == ("C-1", "T-1")
    assert responder._handover.lines == [f"{ALEX}How are", f"{SAID}Fine, thanks."]
    assert LISTENING not in gateway.sessions[0].prompts[0]


async def test_single_question_one_query(responder, gateway):
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    started = await listen(responder, "how are you")
    await until(lambda: started.finished)
    assert len(gateway.sessions[0].prompts) == 1
    assert started.speech_waiting
    assert await collect_mind(
        responder.mind(user_turn("T-1", "how are you", "U-1"), speech_end_ts=10.0)
    ) == ["Fine, thanks."]
    assert gateway.sessions[0].interrupts == 0
    assert LISTENING not in gateway.sessions[0].prompts[0]


async def test_a_listening_reply_is_ready_with_words_at_its_first_sentence(responder, gateway):
    gateway.script("responder", [TextDelta(text="Fine. "), Hold()])
    await responder.start()
    started = await listen(responder)
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "words"
    assert started.speech_waiting
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    assert (await anext(stream)).text == "Fine. "
    await responder.interrupt()
    assert await collect_mind(stream) == []


async def test_a_listening_reply_is_ready_as_nothing_and_holds_no_speech(responder, gateway):
    gateway.script("responder", reply("<|nothing|>"))
    await responder.start()
    started = await listen(responder)
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "nothing"
    assert not started.speech_waiting


async def test_a_tool_call_runs_at_its_start_and_names_the_act_turn(responder, gateway, tasks):
    tool = next(tool for tool in responder._tools.tools if tool.name == "start_task")
    args = {"said": "q", "question": "q", "done_when": "it", "effort": "low", "model": "sonnet"}
    call = RunTool("start_task", tool.handler, args)
    gateway.script(
        "responder",
        [
            ToolStarted(name="Read"),
            ToolStarted(name="mcp__jarvis__start_task"),
            call,
            TextDelta(text="Started."),
            RESULT,
        ],
    )
    await responder.start()
    started = await listen(responder, on_act=lambda: "T-act")
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "tool"
    await until(lambda: tasks.records)
    assert len(tasks.records) == 1
    assert responder.origin[1] == "T-act"
    assert responder.answering == "T-act"
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    ) == ["Started."]
    assert responder.origin[1] == "T-1"


async def test_a_read_tool_call_leaves_a_listening_reply_unready(responder, gateway):
    gateway.script("responder", [ToolStarted(name="Read"), Hold()])
    await responder.start()
    started = await listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    await drain()
    assert not started.ready.is_set()


async def test_a_listening_reply_that_fails_is_ready_as_ended(responder, gateway):
    gateway.script("responder", [Fail(CLIConnectionError("gone"))])
    await responder.start()
    started = await listen(responder)
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "ended"


async def test_a_streamed_piece_absorbs_its_thoughts_and_riders(responder, gateway, context, bus):
    thought = a_thought()
    thoughts = FakeThoughts(thought)
    context._thoughts = thoughts
    responder._thoughts = thoughts
    riders = Riders()
    responder._riders = riders
    rode: list[str] = []
    riders.offer(Rider(key="Q-1", injection=TASK), lambda: rode.append("Q-1"), lambda: None)
    gateway.script("responder", [TextDelta(text="Hm. "), Hold()])
    await responder.start()
    absorbed = aiter(bus.subscribe(ThoughtResolved))
    started = await listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    assert TASK.lines[0] in gateway.sessions[0].prompts[-1]
    await until(lambda: started.reached)
    assert thoughts.put_backs == []
    assert rode == ["Q-1"]
    event = await asyncio.wait_for(anext(absorbed), 1.0)
    assert (event.thought_id, event.fate) == ("R-1", "absorbed")


async def test_a_piece_that_fails_before_its_first_event_returns_its_riders(responder, gateway):
    riders = Riders()
    responder._riders = riders
    rode: list[str] = []
    riders.offer(Rider(key="Q-1", injection=TASK), lambda: rode.append("Q-1"), lambda: None)
    gateway.script("responder", [Fail(CLIConnectionError("gone"))])
    await responder.start()
    started = await listen(responder)
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "ended"
    assert riders.waiting("Q-1")
    assert rode == []


async def test_a_failed_query_returns_its_riders_and_a_streamed_one_adds_their_lines_once(
    responder, gateway
):
    riders = Riders()
    responder._riders = riders
    riders.offer(Rider(key="Q-1", injection=TASK), lambda: None, lambda: None)
    gateway.script("responder", [Fail(ConnectionTroubleError("gone"))])
    gateway.script("responder", reply("Fine."))
    await responder.start()
    with pytest.raises(ConnectionTroubleError):
        await collect_mind(responder.mind(user_turn("T-1", "Hello"), speech_end_ts=None))
    assert riders.waiting("Q-1")
    assert TASK.lines[0] not in responder._handover.lines
    await collect_mind(responder.mind(user_turn("T-2", "Again"), speech_end_ts=None))
    assert responder._handover.lines.count(TASK.lines[0]) == 1


async def test_speech_while_writing_interrupts_with_listening(responder, gateway):
    gateway.script(
        "responder",
        [TextDelta(text="Early. "), TextDelta(text="More"), Hold()],
        reply("Fresh."),
    )
    await responder.start()
    first = await listen(responder, "How are")
    await until(lambda: first.speech_waiting)
    second = await responder.listen(heard_run("the urns", 1.0, 2.0), "U-1", 11.0, lambda: None)
    assert second is not first
    assert gateway.sessions[0].interrupts == 1
    assert gateway.sessions[0].prompts[0] == (
        "[Context]: Channel: spoken.\n[Context]: Identity: Alex known.\n[Person: Alex]: How are"
    )
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "the urns", "U-1"), speech_end_ts=11.0)
    )
    assert chunks == ["Fresh."]
    assert gateway.sessions[0].prompts[1].startswith(LISTENING + "\n")
    assert gateway.sessions[0].prompts[1].endswith(f"{ALEX}the urns")
    assert responder._handover.lines == [
        f"{ALEX}How are",
        f"{ALEX}the urns",
        f"{SAID}Fresh.",
    ]


async def test_speech_during_tool_appends(responder, gateway):
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__task_status"),
            AfterAppend(TextDelta(text="Both done."), RESULT),
        ],
    )
    await responder.start()
    first = await listen(responder, "start it", on_act=lambda: "T-act")
    await until(lambda: first.ready.is_set())
    second = await responder.listen(
        heard_run("and also this", 1.0, 2.0), "U-1", 12.0, lambda: "T-2"
    )
    assert second is first
    session = gateway.sessions[0]
    assert session.interrupts == 0
    assert len(session.appended) == 1
    assert session.appended[0].endswith(f"{ALEX}and also this")
    assert len(session.prompts) == 1
    assert first.utterance_id == "U-1" and first.audio_end_ts == 12.0
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "and also this", "U-1"), speech_end_ts=12.0)
    )
    assert chunks == ["Both done."]
    assert responder._handover.lines == [
        f"{ALEX}start it",
        f"{ALEX}and also this",
        f"{SAID}Both done.",
    ]


async def test_incomplete_instruction_waits(responder, gateway, tasks):
    tool = next(tool for tool in responder._tools.tools if tool.name == "start_task")
    args = {"said": "q", "question": "q", "done_when": "it", "effort": "low", "model": "sonnet"}
    gateway.script(
        "responder",
        reply("<|nothing|>"),
        [
            ToolStarted(name="mcp__jarvis__start_task"),
            RunTool("start_task", tool.handler, args),
            TextDelta(text="On it."),
            RESULT,
        ],
    )
    await responder.start()
    first = await listen(responder, "remind me")
    await asyncio.wait_for(first.ready.wait(), 2.0)
    assert first.outcome == "nothing"
    assert tasks.records == []
    second = await responder.listen(
        heard_run("to call Sam", 1.0, 2.0), "U-1", 12.0, lambda: "T-act"
    )
    await asyncio.wait_for(second.ready.wait(), 2.0)
    await until(lambda: tasks.records)
    assert second.outcome == "tool"
    assert responder.origin[1] == "T-act"
    assert not gateway.sessions[0].prompts[1].startswith(LISTENING)


async def act_script(responder, name: str, seen: list[str], args):
    """Returns a script entry that runs the tool `name` and records the origin turn it saw."""
    tool = next(tool for tool in responder._tools.tools if tool.name == name)

    async def handler(_: dict) -> object:
        seen.append(responder.origin[1])
        return await tool.handler(args() if callable(args) else args)

    return RunTool(name, handler, {})


START_ARGS = {"said": "q", "question": "q", "done_when": "it", "effort": "low", "model": "sonnet"}


async def test_correction_reaches_running_task(responder, gateway, tasks):
    seen: list[str] = []
    start = await act_script(responder, "start_task", seen, START_ARGS)
    correct = await act_script(
        responder,
        "message_task",
        seen,
        lambda: {"task_id": tasks.records[0].task_id, "text": "make it two pages"},
    )
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__start_task"),
            start,
            AfterAppend(
                ToolStarted(name="mcp__jarvis__message_task"),
                correct,
                TextDelta(text="Told it."),
                RESULT,
            ),
        ],
    )
    await responder.start()
    first = await listen(responder, "write the summary", on_act=lambda: "T-act-1")
    await until(lambda: tasks.records)
    assert tasks.messages == []
    await responder.listen(
        heard_run("make it two pages", 1.0, 2.0), "U-1", 12.0, lambda: "T-act-2"
    )
    await until(lambda: tasks.messages)
    assert tasks.messages == [(tasks.records[0].task_id, "make it two pages")]
    assert seen == ["T-act-1", "T-act-2"]
    assert gateway.sessions[0].interrupts == 0
    assert first.state == "listening"


async def test_cancellation_reaches_running_task(responder, gateway, tasks):
    seen: list[str] = []
    start = await act_script(responder, "start_task", seen, START_ARGS)
    cancel = await act_script(
        responder, "cancel_task", seen, lambda: {"task_id": tasks.records[0].task_id}
    )
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__start_task"),
            start,
            AfterAppend(
                ToolStarted(name="mcp__jarvis__cancel_task"),
                cancel,
                TextDelta(text="Dropped."),
                RESULT,
            ),
        ],
    )
    await responder.start()
    await listen(responder, "write the summary", on_act=lambda: "T-act-1")
    await until(lambda: tasks.records)
    assert tasks.cancelled == []
    await responder.listen(heard_run("never mind that", 1.0, 2.0), "U-1", 12.0, lambda: "T-act-2")
    await until(lambda: tasks.cancelled)
    assert tasks.cancelled == [tasks.records[0].task_id]
    assert seen == ["T-act-1", "T-act-2"]


async def test_long_dictation_no_restarts(responder, gateway):
    pieces = ["one two", "three four", "five six", "seven eight"]
    gateway.script(
        "responder", *[reply("<|nothing|>") for _ in pieces[:-1]], reply("Noted.")
    )
    await responder.start()
    for number, piece in enumerate(pieces):
        reply_of = await responder.listen(
            heard_run(piece, number, number + 1), "U-1", 10.0 + number, lambda: None
        )
        await asyncio.wait_for(reply_of.ready.wait(), 2.0)
        await until(reply_of.task.done)
    session = gateway.sessions[0]
    assert session.interrupts == 0
    assert [prompt.split(ALEX)[-1] for prompt in session.prompts] == pieces
    assert await collect_mind(
        responder.mind(user_turn("T-1", "seven eight", "U-1"), speech_end_ts=13.0)
    ) == ["Noted."]
    assert all(LISTENING not in prompt for prompt in session.prompts)


async def test_yield_floor_returns_a_released_reply_to_listening_and_states_what_played(
    responder, gateway
):
    gateway.script(
        "responder",
        [TextDelta(text="One. "), TextDelta(text="Two. "), Hold()],
        reply("Next."),
    )
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    assert (await anext(stream)).text == "One. "
    await responder.yield_floor("One")
    assert started.state == "listening"
    assert gateway.sessions[0].interrupts == 0
    assert await collect_mind(stream) == []
    assert f"{SAID}One" in responder._handover.lines
    again = await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0, lambda: None)
    assert again is not started
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert gateway.sessions[0].prompts[1].startswith(f"{LISTENING}\n{SAID}One\n")


async def test_a_yield_after_the_reply_ended_replaces_its_said_line_with_what_played(
    responder, gateway
):
    gateway.script("responder", reply("One. ", "Two."), reply("Next."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.finished)
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    ) == ["One. ", "Two."]
    await responder.yield_floor("One")
    assert f"{SAID}One. Two." not in responder._handover.lines
    assert f"{SAID}One" in responder._handover.lines


async def test_nothing_played_states_nothing_after_the_listening_line(responder, gateway):
    gateway.script("responder", [TextDelta(text="One. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    await responder.yield_floor("")
    await collect_mind(stream)
    assert not any(line.startswith(SAID) for line in responder._handover.lines)
    await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0, lambda: None)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert gateway.sessions[0].prompts[1].startswith(f"{LISTENING}\n{SAID}(nothing)\n")


async def test_a_key_stop_during_a_released_reply_states_what_played(responder, gateway):
    gateway.script("responder", [TextDelta(text="One. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    await responder.interrupt("One")
    await collect_mind(stream)
    assert f"{SAID}One" in responder._handover.lines
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    assert gateway.sessions[0].prompts[1].startswith(f"{LISTENING}\n{SAID}One\n")


async def test_a_steered_listening_reply_records_only_the_sentence_the_room_heard(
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
    await listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.05)
    assert (await anext(stream)).text == "The paper is from 2021. "
    assert await responder.steer(second)
    assert await collect_mind(stream) == ["<|nothing|>"]
    assert gateway.sessions[0].prompts[1] == "[Second thought]: it is from 2019."
    responder.heard("The paper is from 2021.")
    assert responder._handover.lines == [
        f"{ALEX}How are",
        f"{SAID}The paper is from 2021.",
        "[Second thought]: it is from 2019.",
    ]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert [line for line in exchange.lines if line.startswith(SAID)] == [
        f"{SAID}The paper is from 2021."
    ]


async def test_a_listening_exchange_that_published_nothing_hands_its_lines_on(
    responder, gateway, bus
):
    gateway.script("responder", reply("<|nothing|>"), reply("Fine."))
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    first = await listen(responder, "to somebody else")
    await until(lambda: first.finished)
    second = await responder.listen(heard_run("how are you", 1.0, 2.0), "U-1", 11.0, lambda: None)
    assert await collect_mind(
        responder.mind(user_turn("T-1", "how are you", "U-1"), speech_end_ts=11.0)
    ) == ["Fine."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert f"{ALEX}to somebody else" in exchange.lines
    assert f"{ALEX}how are you" in exchange.lines
    assert exchange.lines[-1] == f"{SAID}Fine."
    assert second.exchange.published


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
    await listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    assert thoughts.taken == ["C-1"]
    context_text = await gateway.opens[0]["prompt_context"]()
    assert "[Second thought]: it is from 2019 (from the wiki, line 3)." in context_text
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.05)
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
    assert summarizer.calls == [(None, [f"{ALEX}How are you?", f"{SAID}Fine."], first)]
    assert conversation_section(gateway.opens[1]) == (
        "You are in the middle of a conversation; the next message continues it.\n"
        "Earlier, in summary:\nsummary 1\n"
        f"Most recently, word for word:\n{ALEX}What about the Ellsberg paper?\n"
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
            f"{ALEX}What about the Ellsberg paper?",
            f"{SAID}Two urns.",
            f"{ALEX}And the colours?",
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
        f"Before this message, the conversation went on:\n{ALEX}Go on.\n{SAID}w0 w1 w2\n\n"
        + asked("And then?")
    )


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


async def test_the_spoken_record_enters_the_new_session_once_after_a_handover(
    rolling, gateway, memory
):
    responder, summarizer = rolling
    now = time.time()
    await memory.conversations.open("C-1", now - 600)
    await memory.turns.append(
        turn("T-prev", "C-1", now, "Fine.", speaker="assistant", bridge_text=None)
    )
    gateway.script("responder", reply_at(150, "Fine."))
    gateway.script("responder", PRIMED, reply("Done."))
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1", "Next?")))
    await until(lambda: responder.job_id != first)
    await collect_mind(responder.mind(user_turn("T-2", "And then?")))
    assert f"{SAID}Fine." in gateway.opens[-1]["system_prompt"].read_text()
    context = await gateway.opens[-1]["prompt_context"]()
    assert SAID not in context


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


def second_thought(name: str) -> Injection:
    return Injection(
        kind="second_thought", lines=[f"[Second thought]: {name}."], source_ref=f"R-{name}"
    )


async def test_a_listening_reply_reads_not_generating_and_refuses_a_steer(responder, gateway):
    gateway.script("responder", [TextDelta(text="One."), Hold()])
    await responder.start()
    await listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    assert responder.generating is False
    assert await responder.steer(second_thought("a")) is False


async def test_a_steer_drops_the_sentences_a_released_reply_queued(responder, gateway):
    gateway.script(
        "responder",
        [TextDelta(text="One. "), TextDelta(text="Two. "), Hold()],
        [TextDelta(text="Three."), RESULT],
    )
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    await drain()
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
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
        f"{ALEX}How are you?",
        f"{SAID}Fir",
        "[Second thought]: a.",
        f"{SAID}Sec",
        "[Second thought]: b.",
        f"{SAID}Third.",
    ]


async def test_mind_activity_publishes_each_edge_of_a_generation_and_a_tool_call(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__task_status"),
            AfterAppend(TextDelta(text="Done."), RESULT),
        ],
    )
    await responder.start()
    events = aiter(bus.subscribe(MindActivity))
    started = await listen(responder, "status", on_act=lambda: "T-act")
    await until(lambda: started.ready.is_set())
    await responder.listen(heard_run("please", 1.0, 2.0), "U-1", 12.0, lambda: None)
    await collect_mind(responder.mind(user_turn("T-1", "please", "U-1"), speech_end_ts=12.0))
    seen = []
    while len(seen) < 4:
        event = await asyncio.wait_for(anext(events), 1.0)
        seen.append((event.generating, event.tool))
    assert seen == [(True, False), (True, True), (True, False), (False, False)]


async def test_the_played_words_appear_once_in_the_next_query(responder, gateway, memory):
    await memory.conversations.open("C-1", time.time() - 100)
    await memory.turns.append(
        turn(
            "T-0", "C-1", time.time() - 50, "One two three.", speaker="assistant",
            was_interrupted=True, raw_text="One two three four.",
        )
    )
    gateway.script("responder", [TextDelta(text="One. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    await responder.yield_floor("One two")
    await collect_mind(stream)
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.count("One two") == 1
    assert "Your previous answer was interrupted" not in prompt


async def test_a_piece_that_joins_a_tool_call_supersedes_the_sentences_written_before_it(
    responder, gateway
):
    gateway.script(
        "responder",
        [
            TextDelta(text="On it. "),
            ToolStarted(name="mcp__jarvis__task_status"),
            AfterAppend(TextDelta(text="Done."), RESULT),
        ],
    )
    await responder.start()
    first = await listen(responder, "start it", on_act=lambda: "T-act")
    await until(lambda: first.speech_waiting and responder._handover.session.tool_running)
    await responder.listen(heard_run("and also this", 1.0, 2.0), "U-1", 12.0, lambda: None)
    assert gateway.sessions[0].appended[0].startswith(f"{LISTENING}\n{SAID}(nothing)\n")
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "and also this", "U-1"), speech_end_ts=12.0)
    )
    assert chunks == ["Done."]
