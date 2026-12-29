import asyncio
import time
from pathlib import Path

import pytest
from claude_agent_sdk import CLIConnectionError, ProcessError
from loguru import logger

from jarvis.brain import handover
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation import PRIME
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import SCHEMA_TOOL, Responder
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AgentChanged,
    AnswerUnit,
    ConversationEnded,
    ConversationStarted,
    ExchangeRecorded,
    HandoverState,
    Line,
    MindActivity,
    Opener,
    PlaybackChanged,
    PlaybackCut,
    SessionHandedOver,
    ToolAnswered,
    ToolCalled,
    TurnReceived,
)
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import CallTool, Fail, Hold, RunTool, SlowTool
from tests.fakes.owner import owner as named_owner
from tests.fakes.speak_call import speak
from tests.memory.samples import turn
from tests.turns.fakes import FakeNotices, drain

REPO_CONFIG = Path(__file__).parents[2] / "config"

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)


def reply(*texts: str) -> list:
    return [*speak(*texts), RESULT]


def reply_at(tokens: int, *texts: str) -> list:
    return [*speak(*texts), result_at(tokens)]


def result_at(tokens: int) -> RunResult:
    return RESULT.model_copy(update={"context_tokens": tokens})


PRIMED = [TextDelta(text="ready"), RESULT]
NOTHING_REPLY = [TextDelta(text="<|nothing|>"), RESULT]


def cut_at(speech_id: str, prefix: str) -> PlaybackCut:
    """Returns the playback cut inside the line `speech_id` after the words `prefix`."""
    return PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text=prefix,
        fraction_played=0.5,
        spoken_prefix=prefix,
        speech_id=speech_id,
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


def cut_head(heard: str) -> str:
    """Returns the head of the message after a cut: what he heard of the reply."""
    return f"Before this message, the conversation went on:\n{SAID}{heard}\n\n"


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
        schema = {"type": "object", "properties": {"text": {"type": "string"}}}
        self.tool = Tool("note", "Takes a note.", schema, Act.LOOK, self._note)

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
    notices: FakeNotices | None = None,
):
    holder = []
    tools = JarvisTools(
        lambda name, args, result: holder[0].record_action(name, args, result),
        listening=listening,
        extra=[] if notebook is None else [notebook.tool],
        tool_timeout_s=60.0,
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
            settings,
            config.paths.data_dir / "run" / "policy" / "read.settings.json",
            bus,
            cwd,
            named_owner(owner),
            ledger=SpeechLedger(),
            turns=config.turns,
            plugins=[],
            notices=notices,
        )
    )
    return holder[0]


@pytest.fixture
def notices() -> FakeNotices:
    return FakeNotices()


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
    notices: FakeNotices,
):
    responder = make_responder(gateway, context, config, bus, notebook=notebook, notices=notices)
    yield responder
    await responder.close()


async def collect(stream) -> list[str]:
    return [chunk async for chunk in stream]


async def collect_mind(stream) -> list[str]:
    return [event.text.rstrip("\n") async for event in stream]


async def test_mind_streams_the_reply_from_the_user_text_alone(responder, gateway):
    gateway.script("responder", reply("I am ", "well."))
    await responder.start()
    chunks = await collect_mind(mind_of(responder, user_turn()))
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
            *speak("All ", "quiet. ", "Two", " urns."),
            RESULT,
        ],
    )
    await responder.start()
    events = [event async for event in mind_of(responder, user_turn("T-1"))]
    assert events == [
        AnswerUnit(text="All quiet. ", speech_id="S1"),
        AnswerUnit(text="Two urns.\n\n", speech_id="S1"),
    ]
    assert gateway.sessions[0].prompts == [asked()]


async def test_two_concurrent_minds_run_one_after_the_other(responder, gateway):
    gateway.script("responder", reply("a1 ", "a2 ", "a3"), reply("b1 ", "b2"))
    await responder.start()
    order: list[str] = []

    async def consume(turn_id: str):
        async for event in mind_of(responder, user_turn(turn_id)):
            if isinstance(event, AnswerUnit):
                order.append(event.text.rstrip("\n"))

    await asyncio.gather(consume("T-1"), consume("T-2"))
    assert order == ["a1 a2 a3", "b1 b2"]


async def test_a_conversation_end_keeps_the_session(responder, gateway, bus):
    gateway.script("responder", reply("Kept."))
    await responder.start()
    bus.publish(
        ConversationEnded(ts=1.0, conversation_id="C-1", started_ts=0.0, ended_ts=1.0, n_turns=2)
    )
    await asyncio.sleep(0.05)
    chunks = await collect_mind(mind_of(responder, user_turn()))
    assert len(gateway.opens) == 1
    assert not gateway.sessions[0].closed
    assert chunks == ["Kept."]


async def test_a_listening_reply_after_a_handover_releases_in_the_new_conversation(
    responder, gateway, bus
):
    gateway.script("responder", reply("One."), reply("Two."))
    await responder.start()
    await collect_mind(mind_of(responder, user_turn("T-1")))
    assert responder.origin == ("C-1", "T-1")
    bus.publish(
        ConversationEnded(ts=1.0, conversation_id="C-1", started_ts=0.0, ended_ts=1.0, n_turns=1)
    )
    bus.publish(ConversationStarted(ts=2.0, conversation_id="C-2"))
    await until(lambda: responder._conversation_id == "C-2")
    started = listen(responder)
    assert started.conversation_id == "C-2"
    second = turn(
        "T-2",
        "C-2",
        time.time(),
        "How are",
        speaker="user",
        was_interrupted=False,
        utterance_id="U-1",
    )
    assert await collect_mind(mind_of(responder, second)) == ["Two."]
    assert started.committed
    assert responder.origin == ("C-2", "T-2")


async def test_a_replaced_listening_reply_on_a_session_fork_publishes_no_tool_events(
    responder, gateway, bus
):
    events = aiter(bus.subscribe(ToolCalled, ToolAnswered))
    await unheard(
        responder,
        gateway,
        [[CallTool(SCHEMA_TOOL, {"query": "note"}), *speak("Fine. "), Hold()]],
        [reply("Next.")],
    )
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    again = responder.listen(Line(text="you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(anext(events), 0.2)


async def test_a_replaced_listening_reply_on_a_new_query_publishes_no_tool_events(
    responder, gateway, bus
):
    events = aiter(bus.subscribe(ToolCalled, ToolAnswered))
    await unheard(
        responder,
        gateway,
        [[CallTool(SCHEMA_TOOL, {"query": "note"}), *speak("Fine. "), Hold()]],
        [reply("Next.")],
    )
    assert await collect_mind(mind_of(responder, user_turn("T-2", "go on"))) == ["Next."]
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(anext(events), 0.2)


async def test_a_listening_reply_publishes_its_tool_events_in_order_at_its_release(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__note"),
            ToolCall(name="mcp__jarvis__note", input={"text": "milk"}, id="t-1"),
            ToolOutcome(tool_use_id="t-1", text="saved", is_error=False),
            *speak("Fine."),
            RESULT,
        ],
    )
    await responder.start()
    events = aiter(bus.subscribe(ToolCalled, ToolAnswered))
    started = listen(responder)
    await until(lambda: started.tool_events)
    first = asyncio.ensure_future(anext(events))
    await asyncio.sleep(0.2)
    assert not first.done()
    assert await collect_mind(mind_of(responder, user_turn("T-1", "How are", "U-1"))) == ["Fine."]
    called = await asyncio.wait_for(first, 1.0)
    answered = await asyncio.wait_for(anext(events), 1.0)
    assert (called.call_id, called.name) == ("t-1", "note")
    assert (answered.call_id, answered.result, answered.failed) == ("t-1", "saved", False)


async def test_a_turn_refused_while_usage_is_spent_raises_the_gate_line(responder, gateway):
    line = "You've hit the Claude usage limit, Alex. I'll start again after 3:15am."
    gateway.available = False
    gateway.refusal = line
    with pytest.raises(UsagePausedError) as raised:
        await collect_mind(mind_of(responder, user_turn()))
    assert str(raised.value) == line


async def test_a_turn_during_startup_opens_one_responder_session(responder, gateway):
    gateway.script("responder", reply("Fine."))
    opened = asyncio.Event()
    release = asyncio.Event()
    connect = responder._conversation._connect

    async def slow(summary, carried):
        opened.set()
        await release.wait()
        return await connect(summary, carried)

    responder._conversation._connect = slow
    starting = asyncio.create_task(responder.start())
    await opened.wait()
    turn = asyncio.create_task(collect_mind(mind_of(responder, user_turn())))
    await asyncio.sleep(0)
    release.set()
    assert await turn == ["Fine."]
    await starting
    assert len(gateway.opens) == 1
    assert responder._conversation._handover.session is not None
    assert responder.job_id == gateway.opens[0]["job_id"]


async def test_an_error_result_without_text_raises_a_connection_trouble(responder, gateway):
    gateway.script("responder", [RESULT.model_copy(update={"is_error": True})])
    await responder.start()
    with pytest.raises(ConnectionTroubleError, match="ended without an answer"):
        await collect_mind(mind_of(responder, user_turn()))


async def test_a_connection_failure_at_startup_leaves_the_responder_ready(responder, gateway):
    original = gateway.open_mind

    async def unreachable(*args, **kwargs):
        raise ConnectionTroubleError("connection dropped")

    gateway.open_mind = unreachable
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    assert await responder.start() == "failed"
    logger.remove(sink)
    assert responder._conversation._handover.session is None
    assert any("Responder session stays closed" in warning for warning in warnings)
    gateway.open_mind = original
    gateway.script("responder", reply("Fine."))
    assert await collect_mind(mind_of(responder, user_turn())) == ["Fine."]


async def test_a_connection_failure_mid_thinking_drops_the_session(responder, gateway):
    gateway.script(
        "responder", [ThinkingStarted(), Fail(ConnectionTroubleError("connection dropped"))]
    )
    gateway.script("responder", reply("Fresh."))
    await responder.start()
    with pytest.raises(ConnectionTroubleError):
        await collect_mind(mind_of(responder, user_turn()))
    assert gateway.sessions[0].closed
    assert responder._conversation._handover.session is None
    assert await collect_mind(mind_of(responder, user_turn())) == ["Fresh."]


async def test_a_connection_failure_mid_answer_keeps_the_spoken_sentence(responder, gateway):
    gateway.script(
        "responder", [*speak("One. "), Fail(ConnectionTroubleError("connection dropped"))]
    )
    gateway.script("responder", reply("Fresh."))
    await responder.start()
    stream = mind_of(responder, user_turn())
    spoken = []
    with pytest.raises(ConnectionTroubleError):
        async for event in stream:
            spoken.append(event.text)
    assert spoken == ["One.\n\n"]
    assert gateway.sessions[0].closed
    assert await collect_mind(mind_of(responder, user_turn())) == ["Fresh."]


@pytest.mark.parametrize(
    "error",
    [CLIConnectionError("connection dropped"), ProcessError("process failed")],
)
async def test_a_notices_turn_reports_the_connection_when_the_open_fails(
    responder, gateway, notices, error
):
    async def unreachable(*args, **kwargs):
        raise error

    gateway.open_mind = unreachable
    notices.add(*TASK)
    with pytest.raises(ConnectionTroubleError):
        await collect_mind(responder.answer("C-1", "U-reply"))
    line = responder.failure_line(ConnectionTroubleError("connection dropped"))
    assert line == "I'm having trouble reaching Claude, Alex. I'll try again in a moment."
    assert responder.failing


TASK = ("K-1", "[Status]: the Ellsberg page changed.")


async def test_inject_tells_alex_through_the_same_session(responder, gateway, notices):
    gateway.script("responder", reply("By the way, ", "the page changed."))
    await responder.start()
    notices.add(*TASK)
    assert await collect_mind(responder.answer("C-1", "U-reply")) == [
        "By the way, the page changed."
    ]
    await responder.ended("U-reply", [])
    assert notices.told_keys_so_far == ["K-1"]
    assert gateway.sessions[0].prompts == ["[Status]: the Ellsberg page changed."]
    assert await gateway.opens[0]["prompt_context"]() == ""
    assert responder._conversation._handover.lines == [
        "[Status]: the Ellsberg page changed.",
        f"{SAID}By the way, the page changed.",
    ]


async def test_a_reply_publishes_its_exchange_with_the_actions_and_the_said_text(
    responder, gateway, bus, notebook
):
    note = next(tool for tool in responder._tools.wrapped if tool.name == "note")
    start = RunTool("note", note.handler, {"text": "ambiguity aversion"})
    gateway.script(
        "responder",
        [
            TextDelta(text="I'll look. "),
            ToolStarted(name="note"),
            start,
            *speak("On it."),
            RESULT,
        ],
    )
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    assert await collect_mind(mind_of(responder, user_turn("T-1"))) == ["On it."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert (exchange.conversation_id, exchange.turn_id) == ("C-1", "T-1")
    assert exchange.lines[0:2] == ["[Context]: Channel: spoken.", f"{ALEX}How are you?"]
    action = next(line for line in exchange.lines if line.startswith("[Action]: note("))
    assert action.endswith("-> Noted ambiguity aversion.")
    assert exchange.lines[-1] == f"{SAID}On it."
    assert notebook.notes == ["ambiguity aversion"]


async def test_a_tool_call_publishes_its_call_then_its_answer_then_the_exchange(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__note"),
            ToolCall(name="mcp__jarvis__note", input={"text": "milk"}, id="t-1"),
            ToolOutcome(tool_use_id="t-1", text="saved\n  ok", is_error=False),
            *speak("On it."),
            RESULT,
        ],
    )
    await responder.start()
    events = aiter(bus.subscribe(ToolCalled, ToolAnswered, ExchangeRecorded))
    await collect_mind(mind_of(responder, user_turn("T-1")))
    called = await asyncio.wait_for(anext(events), 1.0)
    answered = await asyncio.wait_for(anext(events), 1.0)
    exchange = await asyncio.wait_for(anext(events), 1.0)
    assert (called.call_id, called.name, called.args) == ("t-1", "note", '{"text": "milk"}')
    assert (answered.call_id, answered.result, answered.failed) == ("t-1", "saved ok", False)
    assert isinstance(exchange, ExchangeRecorded)


async def mind_of(responder, turn):
    """The reply to the one speech line of `turn`, ended once its sentences are read."""
    line = Line(text=turn.text, typed=turn.channel == "text")
    draft = responder._draft
    if draft is not None and draft.utterance_id != turn.utterance_id:
        draft = None
    try:
        async for unit in responder.answer(turn.conversation_id, "U-reply", turn, [line], draft):
            yield unit
    except Exception:
        await responder.ended("U-reply", [])
        raise
    await responder.ended("U-reply", [])


async def heard_nothing_yet(responder, turn) -> list[str]:
    """The sentences of the reply to `turn`, which stays open with no sound played."""
    line = Line(text=turn.text)
    return await collect_mind(responder.answer(turn.conversation_id, "U-reply", turn, [line]))


def listen(responder, text: str = "How are", audio_end_ts: float = 10.0):
    return responder.listen(Line(text=text), "U-1", audio_end_ts)


async def test_a_piece_opens_a_listening_reply_and_the_commit_releases_it(responder, gateway):
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    started = listen(responder)
    await until(lambda: gateway.sessions[0].prompts)
    assert not started.committed
    assert await collect_mind(mind_of(responder, user_turn("T-1", "How are", "U-1"))) == [
        "Fine, thanks."
    ]
    assert started.committed
    assert gateway.sessions[0].prompts == ["[Context]: Channel: spoken.\n[Person: Alex]: How are"]
    assert responder.origin == ("C-1", "T-1")
    assert responder._conversation._handover.lines == [f"{ALEX}How are", f"{SAID}Fine, thanks."]


async def test_a_listening_query_publishes_turn_received_for_its_utterance(responder, gateway, bus):
    events = aiter(bus.subscribe(TurnReceived))
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    listen(responder)
    received = await asyncio.wait_for(anext(events), 2.0)
    assert received.utterance_id == "U-1"


async def test_a_listening_reply_carries_the_hearing_line(responder, gateway):
    gateway.script("responder", reply("Fine."))
    await responder.start()
    started = responder.listen(Line(text="How are", unsure=["How"]), "U-1", 10.0)
    await until(lambda: started.task.done())
    assert "[Hearing]" in "\n".join(started.exchange.context)
    assert '"How"' in "\n".join(started.exchange.context)


async def test_single_question_one_query(responder, gateway):
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    started = listen(responder, "how are you")
    await until(lambda: started.task.done())
    assert len(gateway.sessions[0].prompts) == 1
    assert started.speech_waiting
    assert await collect_mind(mind_of(responder, user_turn("T-1", "how are you", "U-1"))) == [
        "Fine, thanks."
    ]
    assert gateway.sessions[0].interrupts == 0


async def test_a_listening_reply_is_ready_with_words_at_its_first_sentence(responder, gateway):
    gateway.script("responder", [*speak("Fine. "), Hold()])
    await responder.start()
    started = listen(responder)
    await until(lambda started=started: started.outcome is not None)
    assert started.outcome == "words"
    assert started.speech_waiting
    stream = mind_of(responder, user_turn("T-1", "How are", "U-1"))
    assert (await anext(stream)).text == "Fine.\n\n"
    await responder.stop("U-reply")
    await responder.stopped()
    assert await collect_mind(stream) == []


async def test_a_listening_reply_is_ready_as_nothing_and_holds_no_speech(responder, gateway):
    gateway.script("responder", NOTHING_REPLY)
    await responder.start()
    started = listen(responder)
    await until(lambda started=started: started.outcome is not None)
    assert started.outcome == "nothing"
    assert not started.speech_waiting


@pytest.mark.parametrize("utterance", ["How are", "One. Two. Three."])
async def test_a_tool_call_of_a_listening_reply_marks_it_ready_with_the_tool_outcome(
    responder, gateway, utterance
):
    gateway.script(
        "responder",
        [CallTool("mcp__jarvis__note"), *speak("Started."), RESULT],
    )
    await responder.start()
    started = listen(responder, utterance)
    await until(lambda: started.task.done())
    assert started.outcome == "tool"
    assert await collect_mind(mind_of(responder, user_turn("T-1", utterance, "U-1"))) == [
        "Started."
    ]
    assert responder.origin[1] == "T-1"


async def test_incomplete_instruction_waits(responder, gateway):
    gateway.script("responder", NOTHING_REPLY)
    gateway.script("responder", [CallTool("mcp__jarvis__note"), *speak("On it."), RESULT])
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = listen(responder, "remind me")
    await until(lambda first=first: first.outcome is not None)
    assert first.outcome == "nothing"
    second = responder.listen(Line(text="to call Sam"), "U-1", 12.0)
    await until(lambda second=second: second.outcome is not None)
    assert second.outcome == "tool"


async def test_a_long_dictation_of_silent_drafts_reaches_the_session_once(responder, gateway):
    pieces = ["one two", "three four", "five six", "seven eight"]
    for _ in pieces[:-1]:
        gateway.script("responder", NOTHING_REPLY)
    gateway.script("responder", reply("Noted."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    for number in range(len(pieces)):
        so_far = Line(text=" ".join(pieces[: number + 1]))
        reply_of = responder.listen(so_far, "U-1", 10.0 + number)
        await until(lambda reply_of=reply_of: reply_of.outcome is not None)
        await until(reply_of.task.done)
    [prompt] = gateway.sessions[-1].prompts
    assert prompt == asked(" ".join(pieces))
    assert await collect_mind(mind_of(responder, user_turn("T-1", " ".join(pieces), "U-1"))) == [
        "Noted."
    ]


async def test_a_committed_reply_that_published_nothing_hands_its_lines_on(responder, gateway, bus):
    gateway.script("responder", NOTHING_REPLY, reply("Fine."))
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    listen(responder, "to somebody else")
    first = user_turn("T-1", "to somebody else", "U-1")
    await collect_mind(mind_of(responder, first))
    responder.listen(Line(text="how are you"), "U-2", 11.0)
    second = user_turn("T-2", "how are you", "U-2")
    assert await collect_mind(mind_of(responder, second)) == ["Fine."]
    exchange = await asyncio.wait_for(anext(exchanges), 1.0)
    assert f"{ALEX}to somebody else" in exchange.lines
    assert f"{ALEX}how are you" in exchange.lines
    assert exchange.lines[-1] == f"{SAID}Fine."


async def test_a_garbled_turn_meets_the_repair_rule_and_reaches_haiku_as_heard(
    responder, gateway, config
):
    repair = "I didn't quite catch that; could you say the part about the urns again?"
    gateway.script("responder", reply(repair))
    presets = config.paths.config_dir / "presets"
    presets.mkdir(exist_ok=True)
    (presets / "jarvis.preferences.md").write_text(
        (REPO_CONFIG / "presets" / "jarvis.preferences.md").read_text()
    )
    await responder.start()
    garbled = "so the the night in uncertain tea urns what how"
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    chunks = await collect_mind(mind_of(responder, user_turn("T-3", garbled)))
    logger.remove(sink)
    system = gateway.opens[0]["system_prompt"].read_text()
    hearing = " ".join(system.split("## Listening\n", 1)[1].split("\n## ", 1)[0].split())
    assert '"you said what about' in hearing
    assert '"I didn\'t quite catch that."' in " ".join(system.split())
    assert gateway.sessions[0].prompts == [asked(garbled)]
    assert "".join(chunks) == repair
    assert warnings == []


LONG = "Tell me everything about ambiguity aversion and the Ellsberg urns."
ELLSBERG = "What about the Ellsberg paper?"


@pytest.fixture
async def rolling(gateway, context, config, bus, monkeypatch):
    monkeypatch.setattr(handover, "BACKOFF_S", 0.0)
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
    await collect_mind(mind_of(responder, user_turn()))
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
    await collect_mind(mind_of(responder, user_turn("T-1")))
    await collect_mind(mind_of(responder, user_turn("T-2", ELLSBERG)))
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
    chunks = await collect_mind(mind_of(responder, user_turn("T-3", "And the colours?")))
    assert chunks == ["Three colours."]
    assert gateway.sessions[1].prompts[1] == asked("And the colours?")
    assert responder.context_tokens == 60
    second = responder.job_id
    await collect_mind(mind_of(responder, user_turn("T-4", "Which is riskier?")))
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


async def test_each_handover_publishes_one_session_handed_over(rolling, gateway, bus):
    responder, _ = rolling
    handed = bus.subscribe(SessionHandedOver)
    gateway.script("responder", reply_at(150, "Two urns."))
    gateway.script("responder", PRIMED)
    await responder.start()
    first = responder.job_id
    await collect_mind(mind_of(responder, user_turn("T-1")))
    await until(lambda: responder.job_id != first)
    await asyncio.sleep(0.05)
    handed.close()
    assert [type(event) for event in [event async for event in handed]] == [SessionHandedOver]


async def test_the_swap_waits_for_the_query_in_progress_and_catches_up_on_it(rolling, gateway):
    responder, summarizer = rolling
    release = asyncio.Event()
    last = reply_at(160, "w0 ", "w1 ", "w2")
    last.insert(-1, SlowTool("note", release))
    gateway.script(
        "responder",
        reply_at(50, "Fine."),
        reply_at(150, "Two urns."),
        last,
    )
    gateway.script("responder", PRIMED, reply("Done."))
    await responder.start()
    first = responder.job_id
    await collect_mind(mind_of(responder, user_turn("T-1")))
    summarizer.release.clear()
    await collect_mind(mind_of(responder, user_turn("T-2", ELLSBERG)))
    stream = mind_of(responder, user_turn("T-3", "Go on."))
    head = await anext(stream)
    summarizer.release.set()
    await until(lambda: len(gateway.sessions) == 2 and gateway.sessions[1].prompts == [PRIME])
    await drain()
    assert responder.job_id == first
    assert not gateway.sessions[0].closed
    release.set()
    rest = await collect_mind(stream)
    assert [head.text, *rest] == ["w0 w1 w2\n\n"]
    assert gateway.sessions[0].interrupts == 0
    await until(lambda: responder.job_id == gateway.opens[1]["job_id"])
    assert await collect_mind(mind_of(responder, user_turn("T-4", "And then?"))) == ["Done."]
    assert gateway.sessions[1].prompts[1] == (
        f"Before this message, the conversation went on:\n{ALEX}Go on.\n{SAID}w0 w1 w2\n\n"
        + asked("And then?")
    )


async def test_a_failed_handover_keeps_the_session_and_stops_after_its_retries(rolling, gateway):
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
    await collect_mind(mind_of(responder, user_turn("T-1", LONG)))
    await until(lambda: len(errors) == 3)
    await collect_mind(mind_of(responder, user_turn("T-2")))
    await drain()
    logger.remove(sink)
    assert responder.job_id == first
    assert len(gateway.opens) == 1
    assert len(summarizer.calls) == 3
    assert all("handover" in error and "failed" in error for error in errors)
    await collect_mind(mind_of(responder, user_turn("T-3", ELLSBERG)))
    await until(lambda: len(gateway.opens) == 2 and responder.job_id == gateway.opens[1]["job_id"])
    assert len(summarizer.calls) == 3
    assert "Earlier, in summary" not in conversation_section(gateway.opens[1])


async def test_a_greeting_runs_the_mind_and_an_empty_answer_adds_nothing(responder, gateway):
    gateway.script("responder", [RESULT], reply("Two urns."))
    await responder.start()
    chunks = await collect_mind(mind_of(responder, user_turn("T-1", "hello Jarvis")))
    assert chunks == []
    assert responder.origin == ("C-1", "T-1")
    mind = gateway.sessions[0]
    assert mind.prompts == [asked("hello Jarvis")]
    assert await collect_mind(mind_of(responder, user_turn("T-2", ELLSBERG))) == ["Two urns."]
    assert mind.prompts[1] == asked(ELLSBERG)


async def test_a_remark_for_someone_else_runs_the_mind_and_calls_mute(
    gateway, context, config, bus
):
    listening = FakeListening()
    responder = make_responder(gateway, context, config, bus, listening=listening)
    mute = next(tool for tool in responder._tools.wrapped if tool.name == "mute")
    gateway.script(
        "responder",
        [RunTool("mcp__jarvis__mute", mute.handler), RESULT],
    )
    await responder.start()
    chunks = await collect_mind(mind_of(responder, user_turn("T-1", "that wasn't for you")))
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
    await collect_mind(mind_of(responder, user_turn("T-1", "Next?")))
    await until(lambda: responder.job_id != first)
    await collect_mind(mind_of(responder, user_turn("T-2", "And then?")))
    assert f"{SAID}Fine." in gateway.opens[-1]["system_prompt"].read_text()
    context = await gateway.opens[-1]["prompt_context"]()
    assert SAID not in context


async def test_mind_activity_publishes_each_edge_of_a_generation_and_a_tool_call(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [CallTool("mcp__jarvis__calendar_events"), *speak("Done."), RESULT],
    )
    await responder.start()
    events = aiter(bus.subscribe(MindActivity))
    started = listen(responder, "status")
    await until(lambda: started.outcome is not None)
    await collect_mind(mind_of(responder, user_turn("T-1", "status", "U-1")))
    seen = []
    while len(seen) < 4:
        event = await asyncio.wait_for(anext(events), 1.0)
        seen.append((event.generating, event.tool))
    assert seen == [(True, False), (True, True), (True, False), (False, False)]


async def unheard(responder, gateway, live: list, fork: list) -> object:
    """Starts the responder at a known transcript point and leaves a listening reply unheard.

    `live` holds the asks of the live session and `fork` those of the session fork.
    """
    gateway.script("responder", *live)
    gateway.script("responder", *fork)
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = listen(responder)
    await until(lambda: started.speech_waiting)
    return started


async def test_an_onset_over_an_unheard_reply_opens_a_fork_rewound_before_it(
    responder, gateway, bus
):
    await unheard(responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Next.")])
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    assert gateway.opens[1]["rewind"] == ("s-1", "u-0")
    assert gateway.opens[1]["job_id"] == gateway.opens[0]["job_id"]


async def test_a_running_agent_leaves_the_rewind_open_and_shows_in_mind_activity(
    responder, gateway, bus
):
    events = aiter(bus.subscribe(MindActivity))
    await unheard(responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Next.")])
    bus.publish(
        AgentChanged(ts=time.time(), agent_id="a" * 32, core=1, status="running", running_count=2)
    )
    while (await asyncio.wait_for(anext(events), 1.0)).agents != 2:
        pass
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    assert gateway.opens[1]["rewind"] == ("s-1", "u-0")


async def test_a_superseding_piece_goes_to_the_fork_with_the_reply_gone(responder, gateway, bus):
    started = await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")]
    )
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    live, fork = gateway.sessions
    again = responder.listen(Line(text="How are you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    assert not started.committed and started.task.done()
    assert fork.prompts == [asked("How are you")]
    assert live.prompts == [asked("How are")]
    await until(lambda: live.closed)
    assert responder._conversation._handover.session._session is fork
    assert await collect_mind(mind_of(responder, user_turn("T-1", "How are you", "U-1"))) == [
        "Fine, and you?"
    ]
    assert responder._conversation._handover.lines == [
        f"{ALEX}How are you",
        f"{SAID}Fine, and you?",
    ]


async def test_a_second_rewind_after_a_switch_finds_the_retired_transcript(
    responder, gateway, bus, config
):
    started = await unheard(
        responder,
        gateway,
        [[*speak("Fine. "), Hold()]],
        [[*speak("Fine, and you? "), Hold()]],
    )
    gateway.script("responder", reply("Next."))
    retired = transcript(config, gateway.opens[0]["session_id"])
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    responder.listen(Line(text="you"), "U-1", 12.0)
    await until(lambda: started.task.done() and gateway.sessions[0].closed)
    assert retired.exists()
    await until(lambda: gateway.sessions[1].prompts)
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 3)
    assert gateway.opens[2]["rewind"] == ("s-1", "u-0")
    assert retired.exists()
    live = responder._conversation._handover.session
    gateway.sessions[1].point = (live.session_id, "u-1")
    responder.delete_transcripts()
    assert not retired.exists()


async def test_the_retired_transcript_goes_once_the_new_session_owns_its_point(
    responder, gateway, bus, config
):
    await unheard(
        responder,
        gateway,
        [[*speak("Fine. "), Hold()]],
        [reply("Fine, and you?"), reply("Sure.")],
    )
    retired = transcript(config, gateway.opens[0]["session_id"])
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    again = responder.listen(Line(text="you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    assert retired.exists()
    await collect_mind(mind_of(responder, user_turn("T-1", "How are you", "U-1")))
    fork = gateway.sessions[1]
    fork.point = (gateway.opens[1]["session_id"], "u-1")
    await collect_mind(mind_of(responder, user_turn("T-2", "Next")))
    assert not retired.exists()


AGENT_REPORT = ("agent@a:1", "[Agent tea]: finished: Three PDFs.")


async def test_an_agent_report_reaches_the_session_after_a_fork_switch(
    responder, gateway, bus, notices
):
    await unheard(
        responder,
        gateway,
        [[*speak("Fine. "), Hold()]],
        [reply("Fine, and you?"), NOTHING_REPLY],
    )
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    again = responder.listen(Line(text="you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    await collect_mind(mind_of(responder, user_turn("T-1", "How are you", "U-1")))
    notices.add(*AGENT_REPORT, kind="agent")
    assert await collect_mind(responder.answer("C-1", "U-reply")) == []
    assert gateway.sessions[1].prompts[-1].endswith("[Agent tea]: finished: Three PDFs.")


async def test_a_fork_with_no_piece_is_discarded_when_the_reply_plays(responder, gateway, bus):
    started = await unheard(responder, gateway, [[*speak("Fine. "), Hold()]], [])
    gateway.script("responder", reply("Sure."))
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    live, fork = gateway.sessions
    stream = mind_of(responder, user_turn("T-1", "How are", "U-1"))
    assert (await anext(stream)).text == "Fine.\n\n"
    await responder.stop("U-reply", cut_at("S1", "Fine."))
    await responder.stopped()
    await collect_mind(stream)
    await until(lambda: fork.closed)
    assert started.committed
    assert await collect_mind(mind_of(responder, user_turn("T-2", "go on"))) == ["Sure."]
    assert len(live.prompts) == 1 and live.closed
    assert fork.prompts == []
    assert gateway.sessions[2].prompts == [cut_head("Fine.") + asked("go on")]


async def test_an_onset_after_a_tool_call_opens_a_fork(responder, gateway, bus):
    gateway.script("responder", [*speak("On it. "), CallTool("note"), *speak("Done. "), Hold()])
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = listen(responder)
    await until(lambda: started.tool_events and started.speech_waiting)
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    assert gateway.opens[1]["rewind"] == ("s-1", "u-0")


async def test_a_resumed_session_skips_the_warm_up(gateway, context, config, bus):
    old = "11111111-1111-4111-8111-111111111111"
    transcript(config, old)
    responder = make_responder(gateway, context, config, bus, warm=True)
    responder.restore(HandoverState(summary=None, lines=[], pending=[], point=(old, "u-3")), "C-1")
    gateway.script("responder", PRIMED)
    await responder.start()
    assert gateway.sessions[0].prompts == []
    await responder.close()


async def test_a_fresh_session_warms_at_start(gateway, context, config, bus):
    responder = make_responder(gateway, context, config, bus, warm=True)
    gateway.script("responder", PRIMED)
    await responder.start()
    [warm] = gateway.sessions[0].prompts
    assert warm.startswith("[Status]: ")
    await responder.close()


def held_open(gateway, release: asyncio.Event, fail: bool = False):
    """Makes the next fork open wait for `release`, then open or raise."""
    opened = gateway.open_mind

    async def slow(*args, **kwargs):
        await release.wait()
        if fail:
            raise ConnectionError("unreachable")
        return await opened(*args, **kwargs)

    gateway.open_mind = slow


async def test_a_draft_cut_while_its_fork_opens_switches_to_the_fork(responder, gateway, bus):
    await unheard(responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")])
    release = asyncio.Event()
    held_open(gateway, release)
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    responder.expect_more()
    await asyncio.sleep(0.02)
    again = responder.listen(Line(text="How are you"), "U-1", 12.0)
    release.set()
    await until(lambda: again.task.done())
    live, fork = gateway.sessions
    assert fork.prompts == [asked("How are you")]
    assert "Fine." not in fork.prompts[0]
    assert live.prompts == [asked("How are")]
    assert await collect_mind(mind_of(responder, user_turn("T-1", "How are you", "U-1"))) == [
        "Fine, and you?"
    ]
    recorded = await asyncio.wait_for(anext(exchanges), 1.0)
    assert not any("Fine. " in line for line in recorded.lines)
    assert recorded.lines[-1] == f"{SAID}Fine, and you?"


class HeldFork:
    """Session stand-in for a fork that is still opening; it is closed without a transcript."""

    async def discard(self):
        """Accepts the discard of the fork."""


async def test_a_query_keeps_the_kept_transcripts_while_a_fork_opens(responder, gateway):
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = (gateway.opens[0]["session_id"], "u-0")
    live = responder._conversation._handover.session
    deleted: list[str] = []

    class Kept:
        def delete_transcript(self):
            deleted.append("kept")

    responder._conversation._kept.append(Kept())  # type: ignore[arg-type]
    release = asyncio.Event()

    async def slow(point) -> HeldFork:
        await release.wait()
        return HeldFork()

    live.fork = slow
    responder._conversation._anchor.hold(live)
    responder._conversation._anchor.prepare(live)
    try:
        responder._conversation.begin(live)
        assert deleted == []
    finally:
        release.set()


async def test_a_rewound_draft_leaves_no_assistant_text_in_the_recorded_exchanges(
    responder, gateway, bus
):
    await unheard(responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")])
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    again = responder.listen(Line(text="you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    await collect_mind(mind_of(responder, user_turn("T-1", "How are you", "U-1")))
    recorded = await asyncio.wait_for(anext(exchanges), 1.0)
    assert not any("Fine. " in line for line in recorded.lines)


THREE = "One. Two. Three."
CAUGHT = "[Person: Alex]: said before"


def played(bus, utterance_id: str | None = "R-1"):
    bus.publish(PlaybackChanged(ts=time.time(), playing=True, utterance_id=utterance_id))


async def test_a_piece_after_the_reply_played_starts_a_new_reply(responder, gateway, bus):
    gateway.script("responder", [*speak("Fine. "), Hold()], reply("Next."))
    await responder.start()
    started = listen(responder, THREE)
    await until(lambda: started.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", THREE, "U-1"))
    await anext(stream)
    played(bus)
    responder.listen(Line(text="Four."), "U-2", 20.0)
    await until(lambda: responder._draft is not started)
    await responder.stop("U-reply")
    await responder.stopped()
    await stream.aclose()


async def test_a_released_reply_leaves_the_pieces_of_the_next_utterance_to_a_new_reply(
    responder, gateway
):
    gateway.script("responder", reply("Fine."), reply("Next."))
    await responder.start()
    started = listen(responder, THREE)
    assert await collect_mind(mind_of(responder, user_turn("T-1", THREE, "U-1"))) == ["Fine."]
    second = responder.listen(Line(text="Four."), "U-2", 20.0)
    assert second is not started


async def test_the_drafts_of_one_utterance_reach_the_session_once(responder, gateway, bus):
    pieces = ["one", "two", "three", "four", "five"]
    for _ in pieces[:-1]:
        gateway.script("responder", [*speak("Fine. "), Hold()])
    gateway.script("responder", reply("Done."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = listen(responder, pieces[0])
    await until(lambda: first.speech_waiting)
    for number in range(1, len(pieces)):
        responder.expect_more()
        await until(lambda number=number: len(gateway.sessions) == number + 1)
        so_far = Line(text=" ".join(pieces[: number + 1]))
        sent = responder.listen(so_far, "U-1", 10.0 + number)
        await until(lambda sent=sent: sent.speech_waiting or sent.task.done())
    final = gateway.sessions[-1]
    assert len(final.prompts) == 1
    assert final.prompts == [asked(" ".join(pieces))]
    assert all(opened["rewind"] == ("s-1", "u-0") for opened in gateway.opens[1:])
    assert await collect_mind(mind_of(responder, user_turn("T-1", " ".join(pieces), "U-1"))) == [
        "Done."
    ]


async def test_a_draft_replaced_before_its_query_sends_nothing(responder, gateway):
    gateway.script("responder", reply("Done."))
    await responder.start()
    await responder._conversation.lock.acquire()
    first = responder.listen(Line(text="Open my calendar"), "U-1", 10.0)
    await until(lambda: responder._draft is not None)
    draft = responder._draft
    whole = "Open my calendar and the mail"
    second = responder.listen(Line(text=whole), "U-1", 11.0)
    await until(lambda: responder._draft is not draft)
    responder._conversation.lock.release()
    await until(lambda: second.task.done())
    assert first is not second
    assert gateway.sessions[0].prompts == [asked(whole)]


async def test_a_tool_call_before_the_commit_waits_for_it_and_runs(responder, gateway):
    gateway.script("responder", [*speak("On it. "), Hold()])
    await responder.start()
    started = listen(responder)
    await until(lambda: started.speech_waiting)
    verdict = asyncio.create_task(responder._cleared())
    await asyncio.sleep(0.05)
    assert not verdict.done()
    stream = mind_of(responder, user_turn("T-1", "How are", "U-1"))
    await anext(stream)
    assert await asyncio.wait_for(verdict, 1.0) is True
    await responder.stop("U-reply")
    await responder.stopped()
    await stream.aclose()


async def test_a_tool_call_before_the_commit_is_dropped_when_the_owner_goes_on(
    responder, gateway, bus
):
    await unheard(responder, gateway, [[*speak("On it. "), Hold()]], [reply("Next.")])
    verdict = asyncio.create_task(responder._cleared())
    await asyncio.sleep(0.05)
    assert not verdict.done()
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    responder.listen(Line(text="you"), "U-1", 12.0)
    assert await asyncio.wait_for(verdict, 1.0) is False


async def test_a_tool_call_of_an_injection_reply_runs_at_once(responder, gateway, notices):
    gateway.script("responder", [*speak("Done. "), Hold()])
    await responder.start()
    notices.add("S-1", "[Status]: Done.")
    stream = responder.answer("C-1", "U-reply")
    await anext(stream)
    assert responder._running is not None and responder._running.committed
    assert await asyncio.wait_for(responder._cleared(), 1.0) is True
    await responder.stop("U-reply")
    await stream.aclose()
    await responder.stopped()


def transcript(config, session_id: str):
    """Writes a session transcript into the project folder of the responder's cwd."""
    from claude_agent_sdk._internal.sessions import _canonicalize_path, _get_project_dir

    folder = _get_project_dir(_canonicalize_path(str(config.paths.data_dir / "run" / "responder")))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{session_id}.jsonl"
    path.write_text("{}\n")
    return path


async def test_start_deletes_the_transcripts_left_in_the_project_folder(responder, gateway, config):
    left = transcript(config, "33333333-3333-4333-8333-333333333333")
    gateway.script("responder")
    await responder.start()
    assert not left.exists()


async def test_close_keeps_the_live_transcript_until_delete_transcripts(responder, gateway, config):
    gateway.script("responder")
    await responder.start()
    live = transcript(config, gateway.opens[0]["session_id"])
    await responder.close()
    assert gateway.sessions[0].closed
    assert live.exists()
    responder.delete_transcripts()
    assert not live.exists()


async def test_a_close_under_a_draft_keeps_the_catch_up_lines_it_carried(responder, gateway):
    gateway.script("responder", [*speak("Fine. "), Hold()])
    responder.restore(HandoverState(summary=None, lines=[], pending=[CAUGHT]), "C-1")
    await responder.start()
    started = listen(responder)
    await until(lambda: started.speech_waiting)
    assert CAUGHT in gateway.sessions[0].prompts[0]
    await responder.close()
    assert responder.snapshot().pending == [CAUGHT]


async def test_a_restored_point_resumes_its_transcript_and_the_snapshot_keeps_the_point(
    responder, gateway, config
):
    old = "11111111-1111-4111-8111-111111111111"
    other = "22222222-2222-4222-8222-222222222222"
    kept, gone = transcript(config, old), transcript(config, other)
    responder.restore(HandoverState(summary=None, lines=[], pending=[], point=(old, "u-3")), "C-1")
    gateway.script("responder")
    await responder.start()
    assert gateway.opens[0]["rewind"] == (old, "u-3")
    assert kept.exists() and not gone.exists()
    assert responder.snapshot().point == (old, "u-3")
    await responder.close()
    assert responder.snapshot().point == (old, "u-3")
    responder.delete_transcripts()
    assert not kept.exists()


async def test_a_resumed_session_carries_the_seed_its_session_opened_with(
    responder, gateway, config
):
    old = "11111111-1111-4111-8111-111111111111"
    transcript(config, old)
    state = HandoverState(
        summary="Later summary.",
        lines=["[Person: Alex]: seed line.", "[Person: Alex]: in the transcript."],
        pending=[],
        point=(old, "u-3"),
        seed_summary="Alex asked about tea.",
        seed_lines=["[Person: Alex]: seed line."],
    )
    responder.restore(state, "C-1")
    gateway.script("responder")
    await responder.start()
    conversation = (
        gateway.opens[0]["system_prompt"].read_text().split("## This conversation so far\n", 1)[1]
    )
    assert "Alex asked about tea." in conversation and "Later summary." not in conversation
    assert "seed line." in conversation and "in the transcript." not in conversation
    snapshot = responder.snapshot()
    assert (snapshot.seed_summary, snapshot.seed_lines) == (
        "Alex asked about tea.",
        ["[Person: Alex]: seed line."],
    )


def statuses(responder) -> list[tuple[str, str]]:
    return [(line.id, line.status) for line in responder._ledger.between(0)]


async def test_a_rewound_draft_with_speak_calls_drops_its_lines_and_leaves_no_notice(
    responder, gateway, bus
):
    await unheard(responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")])
    assert statuses(responder) == [("S1", "queued")]
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    again = responder.listen(Line(text="you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    assert statuses(responder) == [("S2", "queued")]


async def test_a_speak_call_draws_no_tool_row_and_no_action_line(responder, gateway, bus):
    events = aiter(bus.subscribe(ToolCalled, ExchangeRecorded))
    gateway.script("responder", reply("Fine."))
    await responder.start()
    await collect_mind(mind_of(responder, user_turn("T-1")))
    exchange = await asyncio.wait_for(anext(events), 1.0)
    assert isinstance(exchange, ExchangeRecorded)
    assert not any(line.startswith("[Action]") for line in exchange.lines)


async def test_a_speak_call_does_not_give_the_reply_the_tool_outcome(responder, gateway):
    gateway.script("responder", [*speak("Fine. "), Hold()])
    await responder.start()
    started = listen(responder)
    await until(lambda: started.speech_waiting)
    assert started.outcome == "words"


async def test_each_draft_is_one_message_of_the_utterance_on_the_anchor(responder, gateway):
    gateway.script("responder", [*speak("Fine. "), Hold()])
    gateway.script("responder", [*speak("Fine. "), Hold()])
    gateway.script("responder", reply("Done."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = listen(responder, "How are")
    await until(lambda: first.speech_waiting)
    second = responder.listen(Line(text="How are you"), "U-1", 11.0)
    await until(lambda: second.speech_waiting)
    third = responder.listen(Line(text="How are you today"), "U-1", 12.0)
    await until(lambda: third.task.done())
    [prompt] = gateway.sessions[2].prompts
    assert prompt == asked("How are you today")
    assert [opened["rewind"] for opened in gateway.opens[1:]] == [("s-1", "u-0")] * 2


async def test_a_handover_between_two_drafts_sends_the_utterance_to_the_new_session_once(
    rolling, gateway
):
    responder, summarizer = rolling
    summarizer.release.clear()
    gateway.script("responder", reply_at(150, "Two urns."), reply_at(60, "Three."))
    gateway.script("responder")
    gateway.script("responder", PRIMED, reply_at(60, "Done."))
    await responder.start()
    first = responder.job_id
    gateway.sessions[0].point = ("s-1", "u-0")
    await collect_mind(mind_of(responder, user_turn("T-1", LONG)))
    draft = listen(responder, "Book the big lab")
    await until(lambda: draft.task.done())
    responder.expect_more()
    summarizer.release.set()
    await until(lambda: responder.job_id != first)
    again = responder.listen(Line(text="Book the big lab on Monday at noon"), "U-1", 12.0)
    await until(lambda: again.task.done())
    prompt = gateway.sessions[-1].prompts[-1]
    assert prompt.count("Book the big lab") == 1 and prompt.count("on Monday at noon") == 1
    assert gateway.opens[1]["rewind"] == ("s-1", "query-1") and gateway.sessions[1].closed
    assert gateway.sessions[1].prompts == []


async def test_the_ledger_numbers_on_in_the_session_a_handover_opens(rolling, gateway):
    responder, _ = rolling
    gateway.script("responder", reply_at(150, "Two urns."))
    gateway.script("responder", PRIMED, reply("Three."))
    await responder.start()
    first = responder.job_id
    await collect_mind(mind_of(responder, user_turn("T-1")))
    await until(lambda: responder.job_id != first)
    assert statuses(responder) == [("S1", "queued")]
    await collect_mind(mind_of(responder, user_turn("T-2", "And then?")))
    assert statuses(responder) == [("S1", "queued"), ("S2", "queued")]


class FakeReflex:
    """Reflex stand-in that records the words it judges and returns scripted openers."""

    def __init__(self, *openers: str | None):
        self.openers = list(openers)
        self.words: list[str] = []
        self.utterances: list[str] = []

    async def opener(
        self, text: str, previous_line: str | None, utterance_id: str
    ) -> Opener | None:
        """Records `text` and `utterance_id` and returns the next scripted opener."""
        self.words.append(text)
        self.utterances.append(utterance_id)
        line = self.openers.pop(0) if self.openers else None
        return None if line is None else Opener(text=line, label="task_ack", probability=0.99)


class HeldReflex(FakeReflex):
    """Reflex stand-in whose judgement waits until `release` is set."""

    def __init__(self, *openers: str | None):
        super().__init__(*openers)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def opener(
        self, text: str, previous_line: str | None, utterance_id: str
    ) -> Opener | None:
        """Signals `entered`, waits for `release` and returns the next scripted opener."""
        self.entered.set()
        await self.release.wait()
        return await super().opener(text, previous_line, utterance_id)


async def test_a_cut_during_the_awaited_opener_ends_the_reply_with_no_query(responder, gateway):
    responder._reflex = HeldReflex("On it.")
    gateway.script("responder", reply("Fine."))
    await responder.start()
    started = listen(responder)
    async with asyncio.timeout(2.0):
        await responder._reflex.entered.wait()
    responder.drop_draft()
    await responder.stopped()
    assert started.task.done()
    assert gateway.sessions[0].prompts == []
    assert responder._conversation._handover.lines == []


async def test_speech_during_the_awaited_opener_opens_the_fork_as_the_query_goes_out(
    responder, gateway
):
    responder._reflex = HeldReflex("On it.")
    gateway.script("responder", reply("Fine."))
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = listen(responder)
    async with asyncio.timeout(2.0):
        await responder._reflex.entered.wait()
    responder.expect_more()
    await drain()
    assert len(gateway.sessions) == 1
    responder._reflex.release.set()
    await until(lambda: started.task.done() and len(gateway.sessions) == 2)
    assert gateway.opens[1]["rewind"] == ("s-1", "u-0")


async def test_a_listening_reply_queues_the_opener_first_and_the_models_lines_follow(
    responder, gateway
):
    responder._reflex = FakeReflex("On it.")
    gateway.script("responder", reply("Let me look."))
    await responder.start()
    started = listen(responder, "Check my calendar")
    await until(lambda: started.task.done())
    chunks = await collect_mind(mind_of(responder, user_turn("T-1", "Check my calendar", "U-1")))
    assert chunks == ["On it.", "Let me look."]
    assert responder._reflex.words == ["Check my calendar"]
    [injected] = gateway.sessions[0].injected
    assert injected is not None
    assert said_text(responder, "S1") == "On it."


async def test_a_reply_without_a_reflex_queues_no_opener(responder, gateway):
    gateway.script("responder", reply("Fine."))
    await responder.start()
    started = listen(responder)
    await until(lambda: started.task.done())
    assert gateway.sessions[0].injected == [None]


async def test_a_rewound_draft_drops_its_opener_line_and_the_regrown_draft_asks_again(
    responder, gateway, bus
):
    responder._reflex = FakeReflex("On it.", "Understood.")
    started = await unheard(
        responder, gateway, [[*reply("Fine. ")]], [NOTHING_REPLY, reply("Next.")]
    )
    assert said_text(responder, "S1") == "On it."
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    again = responder.listen(Line(text="How are you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    assert started is not again
    assert [line.id for line in responder._ledger.between(0)] == ["S3"]
    assert responder._reflex.words == ["How are", "How are you"]
    assert said_text(responder, "S3") == "Understood."


async def test_a_superseded_draft_drops_its_unplayed_opener_line_with_no_held_notice(
    responder, gateway
):
    responder._reflex = FakeReflex("On it.", "Understood.")
    gateway.script("responder", [*speak("Fine. "), Hold()])
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = listen(responder, "Check this")
    await until(lambda: first.speech_waiting)
    assert said_text(responder, "S1") == "On it."
    responder.listen(Line(text="Check this and that"), "U-1", 12.0)
    await until(lambda: len(gateway.sessions) == 2 and gateway.sessions[1].prompts)
    assert "Speech S1" not in gateway.sessions[1].prompts[0]
    assert "S1" not in [line_id for line_id, _ in statuses(responder)]


async def test_the_reflex_stays_off_once_an_opener_played_until_that_reply_ends(
    responder, gateway, bus
):
    responder._reflex = FakeReflex("On it.", "Noted.", "Gladly.")
    gateway.script("responder", reply("Fine."))
    gateway.script("responder", reply("Next."), reply("Done."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = listen(responder, "Check this")
    await until(lambda: first.task.done())
    played(bus)
    await until(lambda: responder._opener_played)
    second = responder.listen(Line(text="Check this and that"), "U-1", 12.0)
    await until(lambda: len(gateway.sessions) == 2 and gateway.sessions[1].prompts)
    assert second is not first
    assert responder._reflex.words == ["Check this"]
    assert await collect_mind(
        mind_of(responder, user_turn("T-1", "Check this and that", "U-1"))
    ) == ["Next."]
    assert not responder._opener_played
    third = responder.listen(Line(text="Thank you"), "U-2", 21.0)
    await until(lambda: len(gateway.sessions[1].prompts) == 2)
    assert third is not first
    assert responder._reflex.words == ["Check this", "Thank you"]


async def test_a_typed_turn_during_a_tool_call_runs_no_reflex(responder, gateway):
    responder._reflex = FakeReflex("On it.", "Noted.")
    gateway.script("responder", [ToolStarted(name="mcp__jarvis__note"), Hold()])
    gateway.script("responder", reply("Done."))
    await responder.start()
    listen(responder, THREE)
    session = responder._conversation._handover.session
    await until(lambda: session is not None and session.tool_running)
    calls = len(responder._reflex.words)
    typed = turn(
        "T-2",
        "C-1",
        time.time(),
        "And also this.",
        speaker="user",
        channel="text",
        was_interrupted=False,
    )
    stream = asyncio.create_task(collect_mind(mind_of(responder, typed)))
    await until(lambda: len(gateway.sessions) == 2 and gateway.sessions[1].prompts)
    assert len(responder._reflex.words) == calls
    stream.cancel()
    await asyncio.gather(stream, return_exceptions=True)
    await responder.stop("U-reply")
    await responder.stopped()


NOTE = "mcp__jarvis__note"


async def test_close_interrupts_a_committed_reply_at_once(responder, gateway):
    session = await committed_over_a_tool(responder, gateway, asyncio.Event())
    await asyncio.wait_for(responder.close(), 5.0)
    assert session.interrupts == 1


def said_text(responder, speech_id: str) -> str | None:
    """Returns the text of the ledger line `speech_id`."""
    return next(line.text for line in responder._ledger.between(0) if line.id == speech_id)


def cut_between(played_ids: list[str], spoken: str = "") -> PlaybackCut:
    """Returns the playback cut that fell between two clauses after the lines `played_ids`."""
    return PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text=spoken,
        fraction_played=1.0,
        spoken_prefix=spoken,
        played_ids=played_ids,
    )


async def committed_over_a_tool(responder, gateway, release: asyncio.Event):
    """Commits a reply whose tool call executes until `release`; returns its fake session."""
    gateway.script(
        "responder",
        [*speak("On it. "), SlowTool(NOTE, release, id="t-1", uuid="u-t1"), Hold()],
        reply("Next."),
    )
    await responder.start()
    started = listen(responder, THREE)
    await until(lambda: started.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", THREE, "U-1"))
    await anext(stream)
    await until(lambda: responder._conversation._handover.session.tool_running)
    return gateway.sessions[0]


async def owners_sequence(responder, gateway, bus, second: list):
    """Drives pieces 1 to 3 (draft, draft, commit) and tool 1 to its result.

    The committed reply speaks "Checking.", runs tool 1 (result uuid `u-t1`) and then `second`.
    Returns the stream of `mind()` and the fake session of the commit.
    """
    gateway.script("responder", [*speak("One. "), Hold()])
    gateway.script("responder", [*speak("Two. "), Hold()])
    gateway.script(
        "responder",
        [*speak("Checking. "), CallTool(NOTE, id="t-1", uuid="u-t1"), *second, Hold()],
    )
    gateway.script("responder", [*speak("Four. "), Hold()])
    gateway.script("responder", [*speak("Five. "), Hold()])
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = listen(responder, "One")
    await until(lambda: first.speech_waiting)
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    piece = responder.listen(Line(text="One Two"), "U-1", 11.0)
    await until(lambda: piece.speech_waiting)
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 3)
    piece = responder.listen(Line(text="One Two Three"), "U-1", 12.0)
    await until(lambda: piece.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", "One Two Three", "U-1"))
    assert (await anext(stream)).text.strip() == "Checking."
    assert piece.committed
    session = gateway.sessions[2]
    await until(lambda: session.steps and session.steps[-1].point == ("fake", "u-t1"))
    return stream, session


async def pieces_four_and_five(responder, gateway, bus, point: tuple[str, str]):
    """Sends pieces 4 and 5 after a stop; piece 4 goes to the fork at `point`, 5 rewinds to it."""
    assert gateway.opens[3]["rewind"] == point
    fourth = responder.listen(Line(text="four"), "U-2", 21.0)
    await until(lambda: fourth.speech_waiting)
    [only] = gateway.sessions[3].prompts
    assert only.splitlines()[-1] == f"{ALEX}four"
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 5)
    assert gateway.opens[4]["rewind"] == point
    responder.listen(Line(text="four five"), "U-2", 23.0)
    await until(lambda: gateway.sessions[4].prompts)
    prompt = gateway.sessions[4].prompts[0]
    assert prompt.splitlines()[-1] == f"{ALEX}four five"


async def test_owners_sequence_a_barge_in_while_tool_two_is_written_stops_at_once(
    responder, gateway, bus
):
    rows = aiter(bus.subscribe(ToolCalled))
    stream, session = await owners_sequence(responder, gateway, bus, [ToolStarted(name=NOTE)])
    await responder.stop("U-reply", cut_between(["S3"], "Checking."))
    await responder.stopped()
    assert session.interrupts == 1
    assert [line.status for line in responder._ledger.between(0)] == ["played"]
    await collect_mind(stream)
    assert [row.call_id for row in [await asyncio.wait_for(anext(rows), 1.0)]] == ["t-1"]
    await pieces_four_and_five(responder, gateway, bus, ("fake", "u-t1"))


async def test_owners_sequence_a_barge_in_while_tool_two_executes_waits_for_its_result(
    responder, gateway, bus
):
    release = asyncio.Event()
    second = [SlowTool(NOTE, release, id="t-2", uuid="u-t2")]
    stream, session = await owners_sequence(responder, gateway, bus, second)
    await until(lambda: "t-2" in responder._conversation._handover.session._open)
    await responder.stop("U-reply", cut_between(["S3"], "Checking."))
    await drain()
    assert session.interrupts == 0 and not responder._rewinding.done()
    release.set()
    await asyncio.wait_for(responder.stopped(), 2.0)
    assert session.interrupts == 1
    await collect_mind(stream)
    await pieces_four_and_five(responder, gateway, bus, ("fake", "u-t2"))


async def test_a_stop_keeps_the_played_line_and_drops_the_cut_and_the_unplayed_ones(
    responder, gateway, memory
):
    gateway.script(
        "responder",
        [*speak("One. "), *speak("Two three four. "), *speak("Five. "), Hold()],
    )
    gateway.script("responder", reply("Next."))
    await responder.start()
    started = listen(responder)
    await until(lambda: started.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", "How are", "U-1"))
    await anext(stream)
    session = gateway.sessions[0]
    await until(lambda: len(session.steps) == 3)
    cut = cut_at("S2", "Two three").model_copy(update={"spoken_prefix": "One. Two three"})
    await responder.stop("U-reply", cut)
    await responder.stopped()
    await collect_mind(stream)
    assert statuses(responder) == [("S1", "played")]
    assert gateway.opens[1]["rewind"] == ("fake", "auto-0")
    assert f"{SAID}One. Two three" in responder._conversation._handover.lines
    assert not any("Five" in line for line in responder._conversation._handover.lines)
    await collect_mind(mind_of(responder, user_turn("T-2", "go on")))
    assert gateway.sessions[1].prompts == [cut_head("One. Two three") + asked("go on")]
    assert "task-notification" not in gateway.sessions[1].prompts[0]


async def test_a_played_opener_before_any_step_rewinds_to_the_prompt_echo(responder, gateway, bus):
    responder._reflex = FakeReflex("On it.")
    gateway.script("responder", [*speak("Let me look. "), Hold()])
    gateway.script("responder", reply("And the mail."))
    await responder.start()
    started = listen(responder, "Check my calendar")
    await until(lambda: started.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", "Check my calendar", "U-1"))
    assert (await anext(stream)).text.strip() == "On it."
    played(bus)
    await until(lambda: responder._opener_played)
    await responder.stop("U-reply", cut_between(["S1"], "On it."))
    await responder.stopped()
    await collect_mind(stream)
    assert gateway.opens[1]["rewind"] == ("fake", "echo-1")
    assert statuses(responder) == []
    assert not responder._opener_played
    assert responder._conversation._handover.lines[:2] == [
        f"{ALEX}Check my calendar",
        f"{SAID}On it.",
    ]
    again = responder.listen(Line(text="and the mail"), "U-2", 12.0)
    await until(lambda: gateway.sessions[1].prompts)
    assert again is not started


async def test_a_stop_without_a_cut_rewinds_a_reply_nothing_of_which_played(responder, gateway):
    gateway.script("responder", reply("One."))
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("fake", "u-0")
    await heard_nothing_yet(responder, user_turn("T-1"))
    assert statuses(responder) == [("S1", "queued")]
    await responder.stop("U-reply")
    await responder.stopped()
    assert statuses(responder) == []
    assert gateway.opens[1]["rewind"] == ("fake", "u-0")
    await collect_mind(mind_of(responder, user_turn("T-2", "go on")))
    again = asked() + "\n[Person: Alex]: go on"
    assert gateway.sessions[1].prompts == [again]


async def test_a_stop_after_the_reply_played_in_full_leaves_the_session_alone(responder, gateway):
    gateway.script("responder", reply("One."))
    await responder.start()
    await collect_mind(mind_of(responder, user_turn("T-1")))
    await responder.ended("U-reply", ["S1"])
    await responder.stop("U-reply")
    await responder.stopped()
    assert len(gateway.opens) == 1
    assert gateway.sessions[0].interrupts == 0


async def test_an_end_or_stop_naming_another_reply_leaves_the_open_one(responder, gateway):
    gateway.script("responder", reply("One."))
    await responder.start()
    await heard_nothing_yet(responder, user_turn("T-1"))
    await responder.ended("U-other", ["S1"])
    await responder.stop("U-other")
    await responder.stopped()
    assert len(gateway.opens) == 1
    await responder.stop("U-reply")
    await responder.stopped()
    assert len(gateway.opens) == 2


async def test_a_stop_without_a_reply_does_nothing(responder, gateway):
    gateway.script("responder", reply("One."))
    await responder.start()
    await responder.stop("U-reply")
    await responder.stopped()
    assert len(gateway.opens) == 1
    assert gateway.sessions[0].interrupts == 0


def failing_forks(gateway, count: int):
    """Makes the next `count` fork opens raise."""
    opened = gateway.open_mind
    left = [count]

    async def open_session(*args, **kwargs):
        if kwargs.get("rewind") is not None and left[0]:
            left[0] -= 1
            raise ConnectionError("unreachable")
        return await opened(*args, **kwargs)

    gateway.open_mind = open_session


@pytest.mark.parametrize(("failures", "rewind"), [(1, ("fake", "u-0")), (2, None)])
async def test_a_stop_whose_fork_fails_tries_once_more_and_then_opens_a_fresh_session(
    responder, gateway, failures, rewind
):
    gateway.script("responder", reply("One."))
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("fake", "u-0")
    await heard_nothing_yet(responder, user_turn("T-1"))
    failing_forks(gateway, failures)
    await responder.stop("U-reply")
    await responder.stopped()
    assert gateway.opens[1]["rewind"] == rewind
    assert gateway.sessions[0].closed
    assert statuses(responder) == []
    await collect_mind(mind_of(responder, user_turn("T-2", "go on")))
    again = asked() + "\n[Person: Alex]: go on"
    assert gateway.sessions[1].prompts == [again]


async def test_a_stop_waits_at_most_the_step_wait_for_an_executing_call(responder, gateway):
    session = await committed_over_a_tool(responder, gateway, asyncio.Event())
    responder._step_wait_s = 0.1
    await responder.stop("U-reply", cut_between(["S1"], "On it."))
    await asyncio.wait_for(responder.stopped(), 2.0)
    assert session.interrupts == 1
    assert gateway.opens[1]["rewind"] == ("fake", "auto-0")


async def test_a_stop_resets_the_opener_latch(responder, gateway):
    await committed_over_a_tool(responder, gateway, asyncio.Event())
    responder._opener_played = True
    responder._step_wait_s = 0.05
    await responder.stop("U-reply", cut_between(["S1"], "On it."))
    await responder.stopped()
    assert not responder._opener_played


async def test_a_stop_cuts_a_draft_at_once_and_its_next_piece_rewinds_it(responder, gateway, bus):
    await unheard(responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")])
    responder.expect_more()
    await until(lambda: len(gateway.sessions) == 2)
    await responder.stop("U-reply")
    await responder.stopped()
    assert gateway.sessions[0].interrupts == 1
    assert statuses(responder) == []
    again = responder.listen(Line(text="How are you"), "U-1", 12.0)
    await until(lambda: again.task.done())
    live, fork = gateway.sessions
    assert fork.prompts == [asked("How are you")]
    assert live.prompts == [asked("How are")]


async def test_a_tool_that_completed_after_a_cut_speak_line_stays_in_the_session(
    responder, gateway
):
    gateway.script(
        "responder",
        [*speak("Sending it now. "), CallTool(NOTE, id="t-1", uuid="u-t1"), Hold()],
        reply("Next."),
    )
    await responder.start()
    started = listen(responder)
    await until(lambda: started.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", "How are", "U-1"))
    await anext(stream)
    session = gateway.sessions[0]
    await until(lambda: session.steps and session.steps[-1].point == ("fake", "u-t1"))
    await responder.stop("U-reply", cut_at("S1", "Sending it"))
    await responder.stopped()
    await collect_mind(stream)
    assert gateway.opens[1]["rewind"] == ("fake", "u-t1")
    assert statuses(responder) == [("S1", "queued")]
    assert f"{SAID}Sending it" in responder._conversation._handover.lines


async def test_a_cut_opener_keeps_a_tool_that_completed_during_it(responder, gateway, bus):
    responder._reflex = FakeReflex("On it.")
    gateway.script("responder", [CallTool(NOTE, id="t-1", uuid="u-t1"), Hold()], reply("Next."))
    await responder.start()
    started = listen(responder, "Note this")
    await until(lambda: started.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", "Note this", "U-1"))
    assert (await anext(stream)).text.strip() == "On it."
    played(bus)
    session = gateway.sessions[0]
    await until(lambda: session.steps and session.steps[-1].point == ("fake", "u-t1"))
    await responder.stop("U-reply", cut_at("S1", "On"))
    await responder.stopped()
    await collect_mind(stream)
    assert gateway.opens[1]["rewind"] == ("fake", "u-t1")


async def test_a_stop_while_the_committed_reply_awaits_its_opener_cancels_it(responder, gateway):
    responder._reflex = HeldReflex("On it.")
    gateway.script(
        "responder", [*speak("Done. "), CallTool(NOTE, id="t-1", uuid="u-t1")], reply("x")
    )
    await responder.start()
    started = listen(responder, "Note this")
    async with asyncio.timeout(2.0):
        await responder._reflex.entered.wait()
    stream = mind_of(responder, user_turn("T-1", "Note this", "U-1"))
    first = asyncio.create_task(anext(stream))
    await drain()
    assert started.committed
    await responder.stop("U-reply")
    await responder.stopped()
    responder._reflex.release.set()
    await until(lambda: started.task.done())
    assert started.cut
    session = gateway.sessions[0]
    assert session.prompts == [] and session.interrupts == 0 and session.steps == []
    first.cancel()


async def test_words_committed_but_never_sent_go_once_with_every_draft_that_follows(
    responder, gateway
):
    responder._reflex = HeldReflex("On it.")
    gateway.script("responder", [*speak("Fine. "), Hold()], reply("x"))
    gateway.script("responder", reply("Done."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    cancelled = listen(responder, "Note this")
    async with asyncio.timeout(2.0):
        await responder._reflex.entered.wait()
    stream = mind_of(responder, user_turn("T-1", "Note this", "U-1"))
    pending = asyncio.create_task(anext(stream))
    await drain()
    await responder.stop("U-reply")
    await responder.stopped()
    responder._reflex.release.set()
    await until(lambda: cancelled.task.done())
    pending.cancel()
    first = responder.listen(Line(text="and"), "U-2", 20.0)
    await until(lambda: first.speech_waiting)
    second = responder.listen(Line(text="and that"), "U-2", 21.0)
    await until(lambda: second.task.done())
    assert gateway.sessions[-1].prompts[-1] == f"{asked('Note this')}\n{ALEX}and that"


async def test_a_stop_closes_the_gate_of_the_reply_and_denies_the_parallel_call(responder, gateway):
    release = asyncio.Event()
    gateway.script(
        "responder",
        [
            *speak("On it. "),
            ToolCall(name=NOTE, input={}, id="t-3"),
            SlowTool(NOTE, release, id="t-2", uuid="u-t2"),
            ToolOutcome(tool_use_id="t-3", text="denied", is_error=True),
            Hold(),
        ],
        reply("Next."),
    )
    await responder.start()
    started = listen(responder)
    await until(lambda: started.speech_waiting)
    stream = mind_of(responder, user_turn("T-1", "How are", "U-1"))
    await anext(stream)
    session = gateway.sessions[0]
    await until(lambda: {"t-2", "t-3"} <= set(responder._conversation._handover.session._open))
    assert await responder._cleared() is True
    await responder.stop("U-reply", cut_at("S1", "On"))
    assert await responder._cleared() is False
    await drain()
    assert session.interrupts == 0
    release.set()
    await asyncio.wait_for(responder.stopped(), 2.0)
    assert session.interrupts == 1
    await collect_mind(stream)
    assert gateway.opens[1]["rewind"] == ("fake", "auto-1")


async def test_a_stop_returns_while_the_tool_executes_and_the_next_query_waits_for_it(
    responder, gateway
):
    release = asyncio.Event()
    session = await committed_over_a_tool(responder, gateway, release)
    gateway.script("responder", reply("Fork."))
    await asyncio.wait_for(responder.stop("U-reply", cut_between(["S1"], "On it.")), 1.0)
    assert session.interrupts == 0 and not responder._rewinding.done()
    following = asyncio.create_task(collect_mind(mind_of(responder, user_turn("T-2", "go on"))))
    await drain()
    assert not following.done() and len(gateway.sessions) == 1
    release.set()
    await asyncio.wait_for(following, 2.0)
    assert session.interrupts == 1
    assert gateway.sessions[1].prompts == [cut_head("On it.") + asked("go on")]
