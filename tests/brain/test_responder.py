import asyncio
import time

import pytest
from claude_agent_sdk import CLIConnectionError, ProcessError, tool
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
    Heard,
    HeardRun,
    Injection,
    MindActivity,
    SubagentFinished,
)
from jarvis.sdk import rolling_handover
from jarvis.sdk.injected_reply import InjectedReply
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.task_ended import TaskEnded
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_reply import text
from jarvis.sdk.tool_started import ToolStarted
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns.riders import Rider, Riders
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import CallTool, Fail, Hold, RunTool
from tests.fakes.owner import owner as named_owner
from tests.memory.samples import turn
from tests.turns.fakes import drain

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


class Notebook:
    """The `note` tool of the responder tests, recording each note it takes."""

    def __init__(self):
        self.notes: list[str] = []
        self.tool = tool(
            "note", "Takes a note.", {"type": "object", "properties": {"text": {"type": "string"}}}
        )(self._note)

    async def _note(self, args: dict) -> dict:
        self.notes.append(args["text"])
        return text(f"Noted {args['text']}.")


def make_responder(
    gateway,
    context,
    config,
    bus,
    owner: str = "Alex",
    summarizer=None,
    listening: FakeListening | None = None,
    warm: bool = False,
    notebook: Notebook | None = None,
):
    holder = []
    tools = JarvisTools(
        lambda name, args, result: holder[0].record_action(name, args, result),
        listening=listening,
        extra=[] if notebook is None else [notebook.tool],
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
            turns=config.turns,
            plugins=[],
        )
    )
    return holder[0]


@pytest.fixture
def notebook() -> Notebook:
    return Notebook()


@pytest.fixture
async def responder(
    gateway: FakeClaudeGateway,
    context: ContextAssembler,
    config: JarvisConfig,
    bus: EventBus,
    notebook: Notebook,
):
    responder = make_responder(gateway, context, config, bus, notebook=notebook)
    yield responder
    await responder.close()


async def collect(stream) -> list[str]:
    return [chunk async for chunk in stream]


async def collect_mind(stream) -> list[str]:
    return [event.text async for event in stream]


async def test_mind_streams_the_reply_from_the_user_text_alone(responder, gateway):
    gateway.script("responder", reply("I am ", "well."))
    await responder.start()
    chunks = await collect_mind(responder.mind(user_turn()))
    assert chunks == ["I am well."]
    [prompt] = gateway.sessions[0].prompts
    assert prompt == asked()
    assert responder.origin == ("C-1", "T-1")
    assert responder.last_result == RESULT
    context = await gateway.opens[0]["prompt_context"]()
    assert context.startswith("[Context]: Now: ")


async def test_mind_yields_complete_sentences_and_drops_the_thinking(responder, gateway):
    gateway.script(
        "responder",
        [
            ThinkingStarted(),
            ThinkingDelta(text="Checking the calendar.\n\n"),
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
    kind="status", lines=["[Status]: the Ellsberg page changed."], source_ref="K-1"
)


async def test_inject_tells_alex_through_the_same_session(responder, gateway):
    gateway.script("responder", reply("By the way, ", "the page changed."))
    await responder.start()
    assert await collect_mind(responder.inject(TASK, "C-1")) == ["By the way, the page changed."]
    assert gateway.sessions[0].prompts == ["[Status]: the Ellsberg page changed."]
    assert await gateway.opens[0]["prompt_context"]() == ""
    assert responder._handover.lines == [
        "[Status]: the Ellsberg page changed.",
        f"{SAID}By the way, the page changed.",
    ]


async def test_answering_names_the_turn_of_mind_and_none_during_an_injection(responder, gateway):
    gateway.script("responder", reply("Hello."), reply("By the way, ", "the page changed."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    assert responder.answering == "T-1"
    await collect_mind(responder.inject(TASK, "C-1"))
    assert responder.answering is None


async def test_a_reply_publishes_its_exchange_with_the_actions_and_the_said_text(
    responder, gateway, bus, notebook
):
    start = RunTool("note", notebook.tool.handler, {"text": "ambiguity aversion"})
    gateway.script(
        "responder",
        [
            TextDelta(text="I'll look. "),
            ToolStarted(name="note"),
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
    action = next(line for line in exchange.lines if line.startswith("[Action]: note("))
    assert action.endswith("-> Noted ambiguity aversion.")
    assert exchange.lines[-1] == f"{SAID}I'll look. On it."
    assert notebook.notes == ["ambiguity aversion"]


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


def listen(responder, text: str = "How are", audio_end_ts: float = 10.0):
    return responder.listen(heard_run(text), "U-1", audio_end_ts)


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
        "[Context]: Channel: spoken.\n[Person: Alex]: How are"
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


async def test_a_held_tool_call_marks_the_reply_ready_and_runs_at_the_commit(responder, gateway):
    gateway.script(
        "responder",
        [CallTool("mcp__jarvis__note"), TextDelta(text="Started."), RESULT],
    )
    await responder.start()
    started = await listen(responder)
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "tool"
    await drain()
    assert not started.finished
    assert responder._hold.state == "armed"
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    ) == ["Started."]
    assert responder._hold.state == "open"
    assert responder.origin[1] == "T-1"


async def test_a_call_in_a_two_sentence_utterance_waits_for_the_commit(responder, gateway):
    gateway.script(
        "responder",
        [CallTool("mcp__jarvis__note"), TextDelta(text="Started."), RESULT],
    )
    await responder.start()
    started = await listen(responder, "One. Two.")
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "tool"
    await drain()
    assert not started.finished
    assert responder._hold.state == "armed"
    assert await collect_mind(
        responder.mind(user_turn("T-1", "One. Two.", "U-1"), speech_end_ts=10.0)
    ) == ["Started."]
    assert responder._hold.state == "open"


async def test_a_call_after_the_third_sentence_runs_while_speech_continues(responder, gateway):
    gateway.script(
        "responder",
        [CallTool("mcp__jarvis__note"), TextDelta(text="Started."), RESULT],
    )
    await responder.start()
    started = await listen(responder, "One. Two. Three.")
    await until(lambda: started.finished)
    assert responder._hold.state == "open"
    assert started.outcome != "tool"
    assert await collect_mind(
        responder.mind(user_turn("T-1", "One. Two. Three.", "U-1"), speech_end_ts=10.0)
    ) == ["Started."]


async def test_the_acknowledgement_streams_and_the_held_call_runs_after_it_at_the_commit(
    responder, gateway
):
    gateway.script(
        "responder",
        [TextDelta(text="On it. "), CallTool("mcp__jarvis__note"), TextDelta(text="Done."), RESULT],
    )
    await responder.start()
    started = await listen(responder, "Note this.")
    await until(lambda: started.speech_waiting and responder._handover.session.tool_running)
    await drain()
    assert not started.finished
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "Note this.", "U-1"), speech_end_ts=10.0)
    )
    assert [chunk.strip() for chunk in chunks] == ["On it.", "Done."]


async def test_a_new_piece_cancels_the_held_call_and_starts_a_new_query(responder, gateway):
    gateway.script(
        "responder",
        [TextDelta(text="On it. "), CallTool("mcp__jarvis__note"), TextDelta(text="Late."), RESULT],
        reply("Fresh."),
    )
    await responder.start()
    first = await listen(responder, "Note this.")
    await until(lambda: first.speech_waiting and responder._handover.session.tool_running)
    second = await responder.listen(heard_run("And that.", 1.0, 2.0), "U-1", 11.0)
    assert second is not first
    assert first.cut
    session = gateway.sessions[0]
    assert session.interrupts == 1
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "And that.", "U-1"), speech_end_ts=11.0)
    )
    assert chunks == ["Fresh."]
    assert session.prompts[1].startswith(f"{LISTENING}\n{SAID}(nothing)\n")


@pytest.mark.parametrize(
    ("count", "before", "after"),
    [(1, 1, 1), (3, 3, 3), (4, 3, 4), (6, 3, 4), (8, 4, 4)],
)
async def test_the_first_sentences_interrupt_and_later_ones_queue(
    responder, gateway, count, before, after
):
    gateway.script("responder", *[reply("Noted.") for _ in range(after)])
    await responder.start()
    for number in range(1, count + 1):
        piece = await responder.listen(
            heard_run(f"Sentence {number}.", number, number + 1), "U-1", 10.0 + number
        )
        await until(lambda piece=piece: piece.finished)
    session = gateway.sessions[0]
    assert len(session.prompts) == before
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "Sentence.", "U-1"), speech_end_ts=10.0 + count)
    )
    assert chunks == ["Noted."]
    assert len(session.prompts) == after
    assert f"Sentence {count}." in session.prompts[-1]
    if count > 3:
        assert "Sentence 4." in session.prompts[-1]


async def test_a_pause_inside_a_sentence_counts_with_the_sentence_it_completes(
    responder, gateway
):
    gateway.script("responder", *[reply("Noted.") for _ in range(4)])
    await responder.start()
    for number, words in enumerate(["One. Two", " still two.", "Three.", "Four."]):
        piece = await responder.listen(heard_run(words, number, number + 1), "U-1", 10.0 + number)
        await until(lambda piece=piece: piece.finished)
    assert len(gateway.sessions[0].prompts) == 3


async def test_a_subagent_that_ends_between_queries_publishes_and_its_reply_waits_for_inject(
    responder, gateway, bus
):
    gateway.script("responder", reply("Started."))
    await responder.start()
    events = aiter(bus.subscribe(SubagentFinished))
    session = gateway.sessions[0]
    session.put_aside(
        TaskEnded(task_id="t1", status="completed", summary="Three PDFs.", during_query=False)
    )
    event = await asyncio.wait_for(anext(events), 1.0)
    assert (event.source_ref, event.reply_waits, event.summary) == (
        "subagent@t1",
        True,
        "Three PDFs.",
    )
    session.put_aside(InjectedReply(text="It found three PDFs.", origin="task-notification"))
    injection = Injection(kind="status", lines=["[Status]: done"], source_ref="subagent@t1")
    assert await collect_mind(responder.inject(injection, "C-1")) == ["It found three PDFs."]
    assert session.prompts == []
    assert responder.streamed(injection)
    assert responder._handover.lines[-1] == f"{SAID}It found three PDFs."


async def test_a_subagent_that_ends_inside_a_query_publishes_with_no_waiting_reply(
    responder, gateway, bus
):
    gateway.script("responder", reply("Started."))
    await responder.start()
    events = aiter(bus.subscribe(SubagentFinished))
    gateway.sessions[0].put_aside(
        TaskEnded(task_id="t2", status="completed", summary="Done.", during_query=True)
    )
    event = await asyncio.wait_for(anext(events), 1.0)
    assert not event.reply_waits
    assert "subagent@t2" not in responder._finished


async def test_a_schema_search_leaves_a_listening_reply_unready(responder, gateway):
    gateway.script("responder", [ToolStarted(name="ToolSearch"), Hold()])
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


async def test_a_streamed_piece_absorbs_its_riders(responder, gateway):
    riders = Riders()
    responder._riders = riders
    rode: list[str] = []
    riders.offer(Rider(key="Q-1", injection=TASK), lambda: rode.append("Q-1"), lambda: None)
    gateway.script("responder", [TextDelta(text="Hm. "), Hold()])
    await responder.start()
    started = await listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    assert TASK.lines[0] in gateway.sessions[0].prompts[-1]
    await until(lambda: started.reached)
    assert rode == ["Q-1"]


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
    second = await responder.listen(heard_run("the urns", 1.0, 2.0), "U-1", 11.0)
    assert second is not first
    assert gateway.sessions[0].interrupts == 1
    assert gateway.sessions[0].prompts[0] == (
        "[Context]: Channel: spoken.\n[Person: Alex]: How are"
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


async def test_incomplete_instruction_waits(responder, gateway):
    gateway.script(
        "responder",
        reply("<|nothing|>"),
        [CallTool("mcp__jarvis__note"), TextDelta(text="On it."), RESULT],
    )
    await responder.start()
    first = await listen(responder, "remind me")
    await asyncio.wait_for(first.ready.wait(), 2.0)
    assert first.outcome == "nothing"
    second = await responder.listen(heard_run("to call Sam", 1.0, 2.0), "U-1", 12.0)
    await asyncio.wait_for(second.ready.wait(), 2.0)
    assert second.outcome == "tool"
    assert not second.finished
    assert not gateway.sessions[0].prompts[1].startswith(LISTENING)


async def test_long_dictation_no_restarts(responder, gateway):
    pieces = ["one two", "three four", "five six", "seven eight"]
    gateway.script(
        "responder", *[reply("<|nothing|>") for _ in pieces[:-1]], reply("Noted.")
    )
    await responder.start()
    for number, piece in enumerate(pieces):
        reply_of = await responder.listen(
            heard_run(piece, number, number + 1), "U-1", 10.0 + number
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
    again = await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0)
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
    await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0)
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


async def test_a_listening_exchange_that_published_nothing_hands_its_lines_on(
    responder, gateway, bus
):
    gateway.script("responder", reply("<|nothing|>"), reply("Fine."))
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    first = await listen(responder, "to somebody else")
    await until(lambda: first.finished)
    second = await responder.listen(heard_run("how are you", 1.0, 2.0), "U-1", 11.0)
    assert await collect_mind(
        responder.mind(user_turn("T-1", "how are you", "U-1"), speech_end_ts=11.0)
    ) == ["Fine."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert f"{ALEX}to somebody else" in exchange.lines
    assert f"{ALEX}how are you" in exchange.lines
    assert exchange.lines[-1] == f"{SAID}Fine."
    assert second.exchange.published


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
async def rolling(gateway, context, config, bus, monkeypatch):
    monkeypatch.setattr(rolling_handover, "BACKOFF_S", 0.0)
    summarizer = FakeSummarizer()
    window = windowed(config)
    responder = make_responder(gateway, context, window, bus, summarizer=summarizer)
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
    gateway, context, config, bus
):
    listening = FakeListening()
    responder = make_responder(
        gateway, context, config, bus, listening=listening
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


async def test_mind_activity_publishes_each_edge_of_a_generation_and_a_tool_call(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [CallTool("mcp__jarvis__calendar_events"), TextDelta(text="Done."), RESULT],
    )
    await responder.start()
    events = aiter(bus.subscribe(MindActivity))
    started = await listen(responder, "status")
    await until(lambda: started.ready.is_set())
    await collect_mind(responder.mind(user_turn("T-1", "status", "U-1"), speech_end_ts=10.0))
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



