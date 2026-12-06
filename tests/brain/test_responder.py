import asyncio
import time
from pathlib import Path

import pytest
from claude_agent_sdk import CLIConnectionError, ProcessError, tool
from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.reply import Reply
from jarvis.brain.responder import EMPTY, LISTENING, PRIME, SCHEMA_TOOL, Responder
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.brain.speech_notice import SpeechNotice
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AgentChanged,
    AnswerUnit,
    ConversationEnded,
    ConversationStarted,
    ExchangeRecorded,
    FinalTranscript,
    HandoverState,
    Heard,
    HeardRun,
    Injection,
    MindActivity,
    Opener,
    PlaybackChanged,
    PlaybackCut,
    SessionHandedOver,
    SpeechStarted,
    ToolAnswered,
    ToolCalled,
    ToolRowsDropped,
    TurnReceived,
    Word,
)
from jarvis.sdk import rolling_handover
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_reply import text
from jarvis.sdk.tool_started import ToolStarted
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_room import FakeRoom
from tests.fakes.fake_sdk_session import CallTool, Fail, Hold, RunTool
from tests.fakes.owner import owner as named_owner
from tests.fakes.speak_call import speak
from tests.memory.samples import turn
from tests.turns.fakes import drain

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
        speech_prefix=prefix,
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
            HearingNotes(bus, config.audio.unsure_confidence),
            settings,
            [config.paths.wiki_dir],
            [],
            config.paths.data_dir / "run" / "policy" / "read.settings.json",
            bus,
            cwd,
            named_owner(owner),
            speakers=SpeakerRuns(named_owner(owner)),
            voice=StubVoice(),
            ledger=SpeechLedger(),
            notice=SpeechNotice(named_owner(owner)),
            room=FakeRoom(),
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
    return [event.text.rstrip("\n") async for event in stream]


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
            *speak("All ", "quiet. ", "Two", " urns."),
            RESULT,
        ],
    )
    await responder.start()
    events = [event async for event in responder.mind(user_turn("T-1"))]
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
        async for event in responder.mind(user_turn(turn_id)):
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
    chunks = await collect_mind(responder.mind(user_turn()))
    assert len(gateway.opens) == 1
    assert not gateway.sessions[0].closed
    assert chunks == ["Kept."]


async def test_a_listening_reply_after_a_handover_releases_in_the_new_conversation(
    responder, gateway, bus
):
    gateway.script("responder", reply("One."), reply("Two."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    assert responder.origin == ("C-1", "T-1")
    bus.publish(
        ConversationEnded(ts=1.0, conversation_id="C-1", started_ts=0.0, ended_ts=1.0, n_turns=1)
    )
    bus.publish(ConversationStarted(ts=2.0, conversation_id="C-2"))
    await until(lambda: responder._conversation_id == "C-2")
    started = await listen(responder)
    assert started.conversation_id == "C-2"
    second = turn(
        "T-2", "C-2", time.time(), "How are", speaker="user", was_interrupted=False,
        utterance_id="U-1",
    )
    assert await collect_mind(responder.mind(second, speech_end_ts=10.05)) == ["Two."]
    assert started.state == "live"
    assert responder.origin == ("C-2", "T-2")


async def test_a_rewound_reply_drops_the_rows_of_its_tool_calls(responder, gateway, bus):
    events = aiter(bus.subscribe(ToolRowsDropped))
    started = await unheard(
        responder,
        gateway,
        [[CallTool(SCHEMA_TOOL, {"query": "note"}), *speak("Fine. "), Hold()]],
        [reply("Next.")],
    )
    assert not started.acted
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: again.finished)
    dropped = await asyncio.wait_for(anext(events), 1.0)
    assert dropped.call_ids == started.call_ids and len(dropped.call_ids) == 1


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
        "responder", [*speak("One. "), Fail(ConnectionTroubleError("connection dropped"))]
    )
    gateway.script("responder", reply("Fresh."))
    await responder.start()
    stream = responder.mind(user_turn())
    spoken = []
    with pytest.raises(ConnectionTroubleError):
        async for event in stream:
            spoken.append(event.text)
    assert spoken == ["One.\n\n"]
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
            *speak("On it."),
            RESULT,
        ],
    )
    await responder.start()
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    assert await collect_mind(responder.mind(user_turn("T-1"))) == ["On it."]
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
    await collect_mind(responder.mind(user_turn("T-1")))
    called = await asyncio.wait_for(anext(events), 1.0)
    answered = await asyncio.wait_for(anext(events), 1.0)
    exchange = await asyncio.wait_for(anext(events), 1.0)
    assert (called.call_id, called.name, called.args) == ("t-1", "note", '{"text": "milk"}')
    assert (answered.call_id, answered.result, answered.failed) == ("t-1", "saved ok", False)
    assert isinstance(exchange, ExchangeRecorded)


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


async def test_a_listening_query_publishes_turn_received_for_its_utterance(
    responder, gateway, bus
):
    events = aiter(bus.subscribe(TurnReceived))
    gateway.script("responder", reply("Fine, ", "thanks."))
    await responder.start()
    await listen(responder)
    received = await asyncio.wait_for(anext(events), 2.0)
    assert received.utterance_id == "U-1"


async def test_a_listening_reply_carries_the_hearing_line(responder, gateway):
    gateway.script("responder", reply("Fine."))
    await responder.start()
    responder._hearing._final = FinalTranscript(
        ts=1.0,
        utterance_id="U-1",
        text="How are",
        raw_text="How are",
        words=[Word(text="How", start_ts=0.0, end_ts=0.5, confidence=0.1)],
        tokens=[],
        corrections=[],
        t_start=0.0,
        t_end=1.0,
        mean_confidence=0.1,
    )
    started = await listen(responder)
    await until(lambda: started.finished)
    assert "[Hearing]" in "\n".join(started.exchange.context)
    assert '"How"' in "\n".join(started.exchange.context)


async def test_a_superseded_listening_reply_logs_its_unheard_length(responder, gateway):
    gateway.script("responder", reply("Quiet words."), reply("Next."))
    await responder.start()
    first = await listen(responder)
    await until(lambda: first.finished)
    lines: list[str] = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        await listen(responder, "so", 12.0)
    finally:
        logger.remove(sink)
    assert any("Listening reply superseded" in line and "framed=True" in line for line in lines)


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
    gateway.script("responder", [*speak("Fine. "), Hold()])
    await responder.start()
    started = await listen(responder)
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "words"
    assert started.speech_waiting
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    assert (await anext(stream)).text == "Fine.\n\n"
    await responder.interrupt()
    assert await collect_mind(stream) == []


async def test_a_listening_reply_is_ready_as_nothing_and_holds_no_speech(responder, gateway):
    gateway.script("responder", NOTHING_REPLY)
    await responder.start()
    started = await listen(responder)
    await asyncio.wait_for(started.ready.wait(), 2.0)
    assert started.outcome == "nothing"
    assert not started.speech_waiting


@pytest.mark.parametrize("utterance", ["How are", "One. Two.", "One. Two. Three."])
async def test_a_tool_call_of_a_listening_reply_runs_at_once(responder, gateway, utterance):
    gateway.script(
        "responder",
        [CallTool("mcp__jarvis__note"), *speak("Started."), RESULT],
    )
    await responder.start()
    started = await listen(responder, utterance)
    await until(lambda: started.finished)
    assert started.outcome == "tool"
    assert await collect_mind(
        responder.mind(user_turn("T-1", utterance, "U-1"), speech_end_ts=10.0)
    ) == ["Started."]
    assert responder.origin[1] == "T-1"


async def test_incomplete_instruction_waits(responder, gateway):
    gateway.script(
        "responder",
        NOTHING_REPLY,
        [CallTool("mcp__jarvis__note"), *speak("On it."), RESULT],
    )
    await responder.start()
    first = await listen(responder, "remind me")
    await asyncio.wait_for(first.ready.wait(), 2.0)
    assert first.outcome == "nothing"
    second = await responder.listen(heard_run("to call Sam", 1.0, 2.0), "U-1", 12.0)
    await asyncio.wait_for(second.ready.wait(), 2.0)
    assert second.outcome == "tool"
    assert not gateway.sessions[0].prompts[1].startswith(LISTENING)


async def test_long_dictation_no_restarts(responder, gateway):
    pieces = ["one two", "three four", "five six", "seven eight"]
    gateway.script(
        "responder", *[NOTHING_REPLY for _ in pieces[:-1]], reply("Noted.")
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
        [*speak("One. ", "Two. "), Hold()],
        reply("Next."),
    )
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    assert (await anext(stream)).text == "One. "
    await responder.yield_floor("One", cut_at("S1", "One"))
    assert started.state == "listening"
    assert gateway.sessions[0].interrupts == 0
    assert await collect_mind(stream) == []
    assert f"{SAID}One" in responder._handover.lines
    again = await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0)
    assert again is not started
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(f"{LISTENING}\n<task-notification>\n<task-id>S1</task-id>\n")
    assert 'Speech S1 stopped after "One": you paused to hear Alex out' in prompt
    assert SAID not in prompt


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
    await responder.yield_floor("One", cut_at("S1", "One"))
    assert f"{SAID}One. Two." not in responder._handover.lines
    assert f"{SAID}One" in responder._handover.lines


async def test_nothing_played_states_nothing_after_the_listening_line(responder, gateway):
    gateway.script("responder", [*speak("One. "), Hold()], reply("Next."))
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
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(f"{LISTENING}\n<task-notification>\n<task-id>S1</task-id>\n")
    assert "Speech S1 held: you chose to hear Alex out first;" in prompt


async def test_a_key_stop_during_a_released_reply_states_what_played(responder, gateway):
    gateway.script("responder", [*speak("One. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    await responder.interrupt("One", cut_at("S1", "One"))
    await collect_mind(stream)
    assert f"{SAID}One" in responder._handover.lines
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(f"{LISTENING}\n<task-notification>\n<task-id>S1</task-id>\n")
    assert 'Speech S1 stopped after "One"' in prompt


async def test_a_listening_exchange_that_published_nothing_hands_its_lines_on(
    responder, gateway, bus
):
    gateway.script("responder", NOTHING_REPLY, reply("Fine."))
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
    garbled ="so the the night in uncertain tea urns what how"
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    chunks = await collect_mind(responder.mind(user_turn("T-3", garbled)))
    logger.remove(sink)
    system = gateway.opens[0]["system_prompt"].read_text()
    hearing = " ".join(system.split("## Listening\n", 1)[1].split("\n## ", 1)[0].split())
    assert '"you said what about' in hearing
    assert "\"I didn't quite catch that.\"" in " ".join(system.split())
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


async def test_each_handover_publishes_one_session_handed_over(rolling, gateway, bus):
    responder, _ = rolling
    handed = bus.subscribe(SessionHandedOver)
    gateway.script("responder", reply_at(150, "Two urns."))
    gateway.script("responder", PRIMED)
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1")))
    await until(lambda: responder.job_id != first)
    await asyncio.sleep(0.05)
    handed.close()
    assert [type(event) for event in [event async for event in handed]] == [SessionHandedOver]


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
    assert [head.text, *rest] == ["w0 w1 w2\n\n"]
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
    gateway.script("responder", [RESULT], reply("Two urns."))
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
        [CallTool("mcp__jarvis__calendar_events"), *speak("Done."), RESULT],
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
    gateway.script("responder", [*speak("One. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    await responder.yield_floor("One two", cut_at("S1", "One two"))
    await collect_mind(stream)
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.count('stopped after "One two"') == 1
    assert "Your previous answer was interrupted" not in prompt





def onset(bus):
    bus.publish(SpeechStarted(ts=time.time(), utterance_id="U-1", onset_ts=time.time()))


async def unheard(responder, gateway, live: list, fork: list) -> object:
    """Starts the responder at a known transcript point and leaves a listening reply unheard.

    `live` holds the asks of the live session and `fork` those of the session fork.
    """
    gateway.script("responder", *live)
    gateway.script("responder", *fork)
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    return started


async def test_an_onset_over_an_unheard_reply_opens_a_fork_rewound_before_it(
    responder, gateway, bus
):
    started = await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Next.")]
    )
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    assert started.anchor == ("s-1", "u-0")
    assert gateway.opens[1]["rewind"] == ("s-1", "u-0")
    assert gateway.opens[1]["job_id"] == gateway.opens[0]["job_id"]


async def test_a_running_agent_leaves_the_rewind_open_and_shows_in_mind_activity(
    responder, gateway, bus
):
    events = aiter(bus.subscribe(MindActivity))
    started = await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Next.")]
    )
    bus.publish(
        AgentChanged(
            ts=time.time(), agent_id="a" * 32, core=1, status="running", running_count=2
        )
    )
    while (await asyncio.wait_for(anext(events), 1.0)).agents != 2:
        pass
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    assert started.anchor == ("s-1", "u-0")
    assert gateway.opens[1]["rewind"] == ("s-1", "u-0")


async def test_a_superseding_piece_goes_to_the_fork_with_the_reply_gone(
    responder, gateway, bus
):
    started = await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")]
    )
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    live, fork = gateway.sessions
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: again.finished)
    assert started.state == "listening" and started.closed
    assert fork.prompts == [f"{asked('How are')}\n{ALEX}you"]
    assert LISTENING not in fork.prompts[0]
    assert live.prompts == [asked("How are")]
    await until(lambda: live.closed)
    assert responder._handover.session._session is fork
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are you", "U-1"), speech_end_ts=12.0)
    ) == ["Fine, and you?"]
    assert responder._handover.lines == [
        f"{ALEX}How are",
        f"{ALEX}you",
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
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: started.closed and gateway.sessions[0].closed)
    assert retired.exists()
    await until(lambda: again.anchor is not None)
    assert again.anchor == ("s-1", "u-0")
    onset(bus)
    await until(lambda: len(gateway.sessions) == 3)
    assert gateway.opens[2]["rewind"] == ("s-1", "u-0")
    assert retired.exists()
    live = responder._handover.session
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
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: again.finished)
    assert retired.exists()
    fork = gateway.sessions[1]
    fork.point = (gateway.opens[1]["session_id"], "u-1")
    await listen(responder, "Next", 30.0)
    await until(lambda: len(fork.prompts) == 2)
    assert not retired.exists()


AGENT_REPORT = Injection(
    kind="agent", lines=["[Agent tea]: finished: Three PDFs."], source_ref="agent@a:1"
)


async def test_an_agent_report_reaches_the_session_after_a_fork_switch(responder, gateway, bus):
    await unheard(
        responder,
        gateway,
        [[*speak("Fine. "), Hold()]],
        [reply("Fine, and you?"), NOTHING_REPLY],
    )
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: again.finished)
    assert await collect_mind(responder.inject(AGENT_REPORT, "C-1")) == []
    assert gateway.sessions[1].prompts[-1].endswith("[Agent tea]: finished: Three PDFs.")


async def test_a_fork_with_no_piece_is_discarded_when_the_reply_plays(responder, gateway, bus):
    started = await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()], reply("Sure.")], []
    )
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    live, fork = gateway.sessions
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    assert (await anext(stream)).text == "Fine.\n\n"
    await responder.interrupt()
    await collect_mind(stream)
    await until(lambda: fork.closed)
    assert started.state == "live"
    assert await collect_mind(responder.mind(user_turn("T-2", "go on"))) == ["Sure."]
    assert len(live.prompts) == 2 and not live.closed
    assert fork.prompts == []


async def test_an_onset_with_nothing_unheard_opens_no_fork(responder, gateway, bus):
    gateway.script("responder", NOTHING_REPLY, reply("Fine."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    onset(bus)
    started = await listen(responder)
    await until(lambda: started.finished)
    onset(bus)
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    ) == ["<|nothing|>"]
    onset(bus)
    await asyncio.sleep(0.05)
    assert len(gateway.sessions) == 1


async def test_an_onset_after_a_tool_call_opens_no_fork(responder, gateway, bus):
    gateway.script(
        "responder", [*speak("On it. "), CallTool("note"), *speak("Done. "), Hold()]
    )
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = await listen(responder)
    await until(lambda: started.acted and started.speech_waiting)
    onset(bus)
    await asyncio.sleep(0.05)
    assert len(gateway.sessions) == 1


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
    assert gateway.sessions[0].prompts == ["Reply with the single word: ready."]
    await responder.close()


async def test_a_cut_reply_reaches_the_next_message_as_a_notice_after_a_rewind_path(
    responder, gateway, bus
):
    gateway.script(
        "responder",
        [*speak("One. ", "Two. "), Hold()],
        reply("Next."),
    )
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    assert (await anext(stream)).text == "One. "
    onset(bus)
    await responder.yield_floor("One", cut_at("S1", "One"))
    await collect_mind(stream)
    onset(bus)
    await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert len(gateway.sessions) == 1
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(f"{LISTENING}\n<task-notification>")
    assert 'Speech S1 stopped after "One"' in prompt


def held_open(gateway, release: asyncio.Event, fail: bool = False):
    """Makes the next fork open wait for `release`, then open or raise."""
    opened = gateway.open

    async def slow(*args, **kwargs):
        await release.wait()
        if fail:
            raise ConnectionError("unreachable")
        return await opened(*args, **kwargs)

    gateway.open = slow


async def test_a_draft_cut_while_its_fork_opens_switches_to_the_fork(
    responder, gateway, bus
):
    await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")]
    )
    release = asyncio.Event()
    held_open(gateway, release)
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    onset(bus)
    await asyncio.sleep(0.02)
    pending = responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    release.set()
    again = await pending
    await until(lambda: again.finished)
    live, fork = gateway.sessions
    assert fork.prompts == [f"{asked('How are')}\n{ALEX}you"]
    assert LISTENING not in fork.prompts[0] and "Fine." not in fork.prompts[0]
    assert live.prompts == [asked("How are")]
    assert await collect_mind(
        responder.mind(user_turn("T-1", "How are you", "U-1"), speech_end_ts=12.0)
    ) == ["Fine, and you?"]
    recorded = await asyncio.wait_for(anext(exchanges), 1.0)
    assert not any("Fine. " in line for line in recorded.lines)
    assert recorded.lines[-1] == f"{SAID}Fine, and you?"


async def test_a_fork_that_fails_to_open_holds_the_unheard_line_in_a_notice(
    responder, gateway, bus
):
    await unheard(responder, gateway, [[*speak("Fine. "), Hold()], reply("Next.")], [])
    release = asyncio.Event()
    held_open(gateway, release, fail=True)
    onset(bus)
    await asyncio.sleep(0.02)
    pending = responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    release.set()
    await pending
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(f"{LISTENING}\n<task-notification>")
    assert "Speech S1 held: you chose to hear Alex out first" in prompt
    assert len(gateway.sessions) == 1


class HeldFork:
    """Session stand-in for a fork that is still opening; it is closed without a transcript."""

    async def discard(self):
        """Accepts the discard of the fork."""


async def test_a_query_keeps_the_kept_transcripts_while_a_fork_opens(responder, gateway):
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = (gateway.opens[0]["session_id"], "u-0")
    live = responder._handover.session
    deleted: list[str] = []

    class Kept:
        def delete_transcript(self):
            deleted.append("kept")

    responder._kept.append(Kept())  # type: ignore[arg-type]
    release = asyncio.Event()

    async def slow() -> HeldFork:
        await release.wait()
        return HeldFork()

    rewound = Reply(None, "C-1", "listening")  # type: ignore[arg-type]
    responder._fork.open(rewound, slow)
    try:
        await collect(responder._query(live, "A query", EMPTY, "R-1", rewound, False, False))
        assert deleted == []
    finally:
        release.set()


async def test_a_rewound_draft_leaves_no_assistant_text_in_the_recorded_exchanges(
    responder, gateway, bus
):
    await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")]
    )
    exchanges = aiter(bus.subscribe(ExchangeRecorded))
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: again.finished)
    await collect_mind(responder.mind(user_turn("T-1", "How are you", "U-1"), speech_end_ts=12.0))
    recorded = await asyncio.wait_for(anext(exchanges), 1.0)
    assert not any("Fine. " in line for line in recorded.lines)


THREE = "One. Two. Three."


def played(bus, utterance_id: str | None = "R-1"):
    bus.publish(PlaybackChanged(ts=time.time(), playing=True, utterance_id=utterance_id))


async def test_a_finished_kept_reply_takes_the_next_piece_at_once(responder, gateway):
    gateway.script("responder", NOTHING_REPLY, reply("Next."))
    await responder.start()
    first = await listen(responder, THREE)
    await until(lambda: first.finished)
    second = responder.listen(heard_run("Four."), "U-2", 20.0)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert not responder._queued
    assert (await second) is not first


async def test_a_draft_rewinds_to_its_anchor_until_the_tail_reaches_three_sentences_then_anchors(
    responder, gateway, bus
):
    gateway.script("responder", NOTHING_REPLY)
    gateway.script("responder", NOTHING_REPLY)
    gateway.script("responder", NOTHING_REPLY, reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = await listen(responder, "One.")
    await until(lambda: first.finished)
    assert first.tail == 1
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    second = await responder.listen(heard_run("Two.", 1.0, 2.0), "U-1", 11.0)
    assert second.tail == 2
    await until(lambda: second.finished)
    onset(bus)
    await until(lambda: len(gateway.sessions) == 3)
    third = await responder.listen(heard_run("Three.", 2.0, 3.0), "U-1", 12.0)
    assert third.tail == 3
    await until(lambda: third.finished)
    assert gateway.opens[2]["rewind"] == ("s-1", "u-0")
    assert "One." in gateway.sessions[2].prompts[0] and "Two." in gateway.sessions[2].prompts[0]
    onset(bus)
    await asyncio.sleep(0.05)
    assert len(gateway.sessions) == 3
    fourth = responder.listen(heard_run("Four.", 3.0, 4.0), "U-1", 13.0)
    await until(lambda: len(gateway.sessions[2].prompts) == 2)
    assert len(gateway.sessions) == 3
    assert (await fourth).tail == 1


async def test_a_reply_that_played_takes_pieces_at_once(responder, gateway, bus):
    gateway.script("responder", [*speak("Fine. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", THREE, "U-1"), speech_end_ts=10.0)
    await anext(stream)
    played(bus)
    responder.listen(heard_run("Four."), "U-2", 20.0)
    await until(lambda: responder._generation is not started)
    assert not responder._queued
    await responder.interrupt()
    await stream.aclose()


async def test_a_piece_queued_when_a_reply_plays_goes_in_at_the_playback(
    responder, gateway, bus
):
    gateway.script("responder", [Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    queued = responder.listen(heard_run("Four."), "U-2", 20.0)
    assert len(responder._queued) == 1 and not queued.done()
    played(bus)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert gateway.sessions[0].prompts[1].endswith(f"{ALEX}Four.")
    assert not responder._queued


async def test_abbreviations_hold_the_tail_below_the_unit(responder, gateway):
    gateway.script("responder", NOTHING_REPLY, NOTHING_REPLY)
    await responder.start()
    first = await listen(responder, "Dr. Ruiz, e.g. now, said so. Then left.")
    await until(lambda: first.finished)
    assert first.tail == 2
    second = await responder.listen(heard_run("Again."), "U-1", 12.0)
    await until(lambda: second.finished)
    assert second is not first


async def test_a_draft_piece_joins_the_running_query_at_once_during_a_tool_call(
    responder, gateway
):
    gateway.script("responder", [ToolStarted(name="mcp__jarvis__note"), Hold()])
    await responder.start()
    started = await listen(responder, THREE)
    session = responder._handover.session
    await until(lambda: session is not None and session.tool_running)
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]))
    try:
        one = responder.listen(heard_run("Four.", 1.0, 2.0), "U-1", 12.0)
        await until(lambda: gateway.sessions[0].appended)
        await until(lambda: any("Piece joins the running query" in line for line in lines))
    finally:
        logger.remove(sink)
    assert len(gateway.sessions[0].appended) == 1
    assert "Four." in gateway.sessions[0].appended[0]
    assert (await one) is started
    assert gateway.sessions[0].interrupts == 0
    assert len(gateway.sessions[0].prompts) == 1
    assert "Four." in started.sent
    assert not responder._queued
    await responder.interrupt()


async def test_six_queued_sentences_during_a_tool_call_join_without_a_cut(responder, gateway):
    gateway.script("responder", [ToolStarted(name="mcp__jarvis__note"), Hold()])
    await responder.start()
    started = await listen(responder, THREE)
    session = responder._handover.session
    await until(lambda: session is not None and session.tool_running)
    six = responder.listen(heard_run("One. Two. Three. Four. Five. Six."), "U-1", 12.0)
    await until(lambda: gateway.sessions[0].appended)
    assert (await six) is started
    assert gateway.sessions[0].interrupts == 0
    assert "Six." in gateway.sessions[0].appended[0]
    await responder.interrupt()


async def test_a_typed_turn_during_a_tool_call_joins_the_running_query(responder, gateway):
    gateway.script("responder", [ToolStarted(name="mcp__jarvis__note"), Hold()])
    await responder.start()
    await listen(responder, THREE)
    session = responder._handover.session
    await until(lambda: session is not None and session.tool_running)
    typed = turn(
        "T-2", "C-1", time.time(), "And also this.", speaker="user", channel="text",
        was_interrupted=False,
    )
    stream = asyncio.create_task(collect_mind(responder.mind(typed)))
    await until(lambda: gateway.sessions[0].appended)
    assert "And also this." in gateway.sessions[0].appended[0]
    assert gateway.sessions[0].interrupts == 0
    stream.cancel()
    await asyncio.gather(stream, return_exceptions=True)
    await responder.interrupt()


async def test_a_piece_of_a_new_utterance_appended_moves_the_reply_to_that_utterance(
    responder, gateway
):
    gateway.script("responder", [ToolStarted(name="mcp__jarvis__note"), Hold()])
    await responder.start()
    started = await listen(responder, THREE)
    session = responder._handover.session
    await until(lambda: session is not None and session.tool_running)
    responder.listen(heard_run("Four. Five. Six."), "U-2", 20.0)
    await until(lambda: gateway.sessions[0].appended)
    await until(lambda: started.utterance_id == "U-2")
    await responder.interrupt()


async def test_pieces_queued_before_a_tool_call_join_the_running_query_when_it_starts(
    responder, gateway
):
    gateway.script("responder", [Hold()])
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    responder.listen(heard_run("Four. Five. Six."), "U-1", 12.0)
    assert responder._queued
    responder._handover.session._tools_running = 1
    responder._tool_started("mcp__jarvis__note")
    await until(lambda: responder._queued == [] and not responder._appending)
    assert responder._queued == []
    await responder.interrupt()


async def test_a_piece_queued_while_the_reply_writes_cuts_it_and_goes_as_a_new_piece(
    responder, gateway
):
    gateway.script("responder", [*speak("Fine, thanks. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: started.speech_waiting)
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]))
    try:
        responder.listen(heard_run("Four."), "U-1", 12.0)
        await until(lambda: len(gateway.sessions[0].prompts) == 2)
    finally:
        logger.remove(sink)
    assert any("Queue cuts the reply at its text" in line and "queued_sentences=1" in line
               for line in lines)
    assert gateway.sessions[0].interrupts == 1
    assert gateway.sessions[0].appended == []
    assert "Four." in gateway.sessions[0].prompts[1]


async def test_a_kept_reply_with_words_waiting_is_cut_at_its_first_text_without_a_rewind(
    responder, gateway, bus
):
    gateway.script("responder", [Hold()], reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    onset(bus)
    await asyncio.sleep(0.05)
    responder.listen(heard_run("Four."), "U-1", 12.0)
    assert len(responder._queued) == 1
    responder._text_started()
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert gateway.sessions[0].interrupts == 1
    assert len(gateway.sessions) == 1
    assert not started.speech_waiting
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(f"{LISTENING}\n[Context]")
    assert SAID not in prompt
    assert "Four." in prompt


async def test_the_text_of_a_reply_cuts_it_when_pieces_wait(responder, gateway):
    gateway.script("responder", [Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    responder.listen(heard_run("Four."), "U-1", 12.0)
    assert len(responder._queued) == 1
    responder._text_started()
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert "Four." in gateway.sessions[0].prompts[1]


async def test_six_queued_sentences_interrupt_the_kept_run_and_go_as_one_piece(
    responder, gateway
):
    gateway.script("responder", [Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    responder.listen(heard_run("A. B. C. D. E."), "U-1", 12.0)
    assert len(responder._queued) == 1
    responder.listen(heard_run("F.", 1.0, 2.0), "U-1", 13.0)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert not responder._queued
    assert gateway.sessions[0].appended == []


async def test_pieces_queued_when_the_kept_run_ends_go_as_one_piece(responder, gateway):
    gateway.script("responder", [Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    one = responder.listen(heard_run("Four.", 1.0, 2.0), "U-1", 12.0)
    two = responder.listen(heard_run("Five.", 2.0, 3.0), "U-1", 13.0)
    assert len(responder._queued) == 2
    await responder.interrupt()
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert not responder._queued
    assert "Four." in gateway.sessions[0].prompts[1] and "Five." in gateway.sessions[0].prompts[1]
    assert (await one) is (await two)


async def test_queued_pieces_reach_the_voice_only_at_the_commit(responder, gateway):
    gateway.script("responder", [Hold()], reply("Fine."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    responder.listen(heard_run("Four.", 1.0, 2.0), "U-1", 12.0)
    assert len(responder._queued) == 1
    assert len(gateway.sessions[0].prompts) == 1
    units = await collect_mind(
        responder.mind(user_turn("T-1", "One. Two. Three. Four.", "U-1"), speech_end_ts=12.0)
    )
    assert units == ["Fine."]
    assert not responder._queued
    assert "Four." in gateway.sessions[0].prompts[1]


async def test_a_pause_stop_continued_in_lowercase_counts_no_sentence_in_the_queue(
    responder, gateway
):
    gateway.script("responder", [Hold()])
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: responder._running is started)
    responder.listen(heard_run("Five. Six."), "U-1", 12.0)
    responder.listen(heard_run("and seven. Eight."), "U-1", 13.0)
    assert responder._queued_count() == 3
    responder.listen(heard_run("Nine.", 3.0, 4.0), "U-1", 14.0)
    assert responder._queued_count() == 4
    await responder.interrupt()


async def test_a_released_reply_leaves_the_pieces_of_the_next_utterance_to_a_new_reply(
    responder, gateway
):
    gateway.script("responder", reply("Fine."), reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    assert await collect_mind(
        responder.mind(user_turn("T-1", THREE, "U-1"), speech_end_ts=10.0)
    ) == ["Fine."]
    second = await responder.listen(heard_run("Four."), "U-2", 20.0)
    assert second is not started


def transcript(config, session_id: str):
    """Writes a session transcript into the project folder of the responder's cwd."""
    from claude_agent_sdk._internal.sessions import _canonicalize_path, _get_project_dir

    folder = _get_project_dir(_canonicalize_path(str(config.paths.data_dir / "run" / "responder")))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{session_id}.jsonl"
    path.write_text("{}\n")
    return path


async def test_start_deletes_the_transcripts_left_in_the_project_folder(
    responder, gateway, config
):
    left = transcript(config, "33333333-3333-4333-8333-333333333333")
    gateway.script("responder")
    await responder.start()
    assert not left.exists()


async def test_close_keeps_the_live_transcript_until_delete_transcripts(
    responder, gateway, config
):
    gateway.script("responder")
    await responder.start()
    live = transcript(config, gateway.opens[0]["session_id"])
    await responder.close()
    assert gateway.sessions[0].closed
    assert live.exists()
    responder.delete_transcripts()
    assert not live.exists()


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
    conversation = gateway.opens[0]["system_prompt"].read_text().split(
        "## This conversation so far\n", 1
    )[1]
    assert "Alex asked about tea." in conversation and "Later summary." not in conversation
    assert "seed line." in conversation and "in the transcript." not in conversation
    snapshot = responder.snapshot()
    assert (snapshot.seed_summary, snapshot.seed_lines) == (
        "Alex asked about tea.",
        ["[Person: Alex]: seed line."],
    )


async def test_a_played_short_reply_is_never_rewound_past(responder, gateway, bus):
    gateway.script("responder", speak("One. ", "Two. "))
    gateway.script("responder", reply("Next."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    assert (await anext(stream)).text == "One. "
    played(bus)
    await until(lambda: started.played)
    await until(lambda: started.finished)
    await responder.yield_floor("One", cut_at("S1", "One"))
    await collect_mind(stream)
    onset(bus)
    await asyncio.sleep(0.1)
    await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert len(gateway.sessions) == 1
    assert 'Speech S1 stopped after "One"' in gateway.sessions[0].prompts[1]


async def test_the_tail_counts_the_joined_text_since_the_anchor(responder, gateway, bus):
    gateway.script("responder", NOTHING_REPLY)
    gateway.script("responder", NOTHING_REPLY)
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = await listen(responder, "One.")
    await until(lambda: first.finished)
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    second = await responder.listen(heard_run("and two.", 1.0, 2.0), "U-1", 11.0)
    assert second.tail == 1


def statuses(responder) -> list[tuple[str, str]]:
    return [(line.id, line.status) for line in responder._ledger.between(0)]


async def test_a_rewound_draft_with_speak_calls_drops_its_lines_and_leaves_no_notice(
    responder, gateway, bus
):
    started = await unheard(
        responder, gateway, [[*speak("Fine. "), Hold()]], [reply("Fine, and you?")]
    )
    assert started.acted is False
    assert statuses(responder) == [("S1", "queued")]
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: again.finished)
    assert statuses(responder) == [("S2", "queued")]
    assert responder._ledger.deviations() == []


async def test_a_kept_run_superseded_mid_queue_holds_its_unplayed_lines(responder, gateway):
    gateway.script("responder", [*speak("One. "), Hold()], reply("Next."))
    await responder.start()
    started = await listen(responder, THREE)
    await until(lambda: started.speech_waiting)
    responder.listen(heard_run("Four."), "U-2", 20.0)
    responder._text_started()
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert statuses(responder)[0] == ("S1", "held")
    prompt = gateway.sessions[0].prompts[1]
    assert prompt.startswith(f"{LISTENING}\n<task-notification>\n<task-id>S1</task-id>")
    assert "Speech S1 held: you chose to hear Alex out first" in prompt


async def test_a_barge_in_marks_the_cut_line_and_the_later_ones_and_the_notice_comes_once(
    responder, gateway
):
    gateway.script(
        "responder",
        [*speak("One. "), *speak("Two. "), *speak("Three. "), Hold()],
        reply("Next."),
        reply("Last."),
    )
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    await responder.yield_floor("One. Tw", cut_at("S2", "Tw"))
    await collect_mind(stream)
    assert statuses(responder) == [("S1", "played"), ("S2", "cut"), ("S3", "held")]
    await responder.listen(heard_run("so", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    prompt = gateway.sessions[0].prompts[1]
    assert 'Speech S2 stopped after "Tw"' in prompt
    assert "Speech S3 held" in prompt
    assert "Speech S1" not in prompt
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    later = gateway.sessions[0].prompts[2]
    assert "Speech S2" not in later and "Speech S3" not in later


async def test_a_line_cut_while_its_call_was_written_gives_one_notice_naming_the_spoken_words(
    responder, gateway
):
    gateway.script(
        "responder", [*speak("One. Two. ", "three")[:2], Hold()], reply("Next."), reply("Last.")
    )
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    await responder.interrupt("One", cut_at("S1", "One"))
    await collect_mind(stream)
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    prompt = gateway.sessions[0].prompts[1]
    assert 'You began a line and stopped after "One" to hear Alex out' in prompt
    assert "<task-id>" not in prompt and "<tool-use-id>" not in prompt
    await collect_mind(responder.mind(user_turn("T-3", "and")))
    assert "You began a line" not in gateway.sessions[0].prompts[2]


async def test_a_stop_between_two_calls_marks_the_finished_lines_played_and_holds_the_rest(
    responder, gateway
):
    gateway.script(
        "responder",
        [*speak("One. "), *speak("Two. "), Hold()],
        reply("Next."),
    )
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    stream = responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0)
    await anext(stream)
    between = cut_at("S1", "One. ").model_copy(update={"speech_id": None, "played_ids": ["S1"]})
    await responder.yield_floor("One.", between)
    await collect_mind(stream)
    assert statuses(responder) == [("S1", "played"), ("S2", "held")]
async def test_a_message_without_owner_speech_carries_no_notice_and_the_next_owner_message_does(
    responder, gateway
):
    gateway.script(
        "responder", reply("One. ", "Two."), reply("Noted."), reply("Fine.")
    )
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.finished)
    await collect_mind(responder.mind(user_turn("T-1", "How are", "U-1"), speech_end_ts=10.0))
    await responder.yield_floor("One", cut_at("S1", "One"))
    injection = Injection(kind="agent", lines=["[Status]: the page changed."], source_ref="R-1")
    await collect_mind(responder.inject(injection, "C-1"))
    assert "task-notification" not in gateway.sessions[0].prompts[1]
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    assert 'Speech S1 stopped after "One"' in gateway.sessions[0].prompts[2]


async def test_the_lines_a_finished_utterance_played_leave_no_notice(responder, gateway):
    gateway.script("responder", reply("One."), reply("Next."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    responder.lines_played(["S1"])
    await responder.interrupt("", None)
    assert statuses(responder) == [("S1", "played")]
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    assert "task-notification" not in gateway.sessions[0].prompts[1]


async def test_a_key_stop_with_no_cut_holds_the_lines_still_queued(responder, gateway):
    gateway.script("responder", reply("One."), reply("Next."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    await responder.interrupt()
    assert statuses(responder) == [("S1", "held")]
    await collect_mind(responder.mind(user_turn("T-2", "go on")))
    assert "Speech S1 held" in gateway.sessions[0].prompts[1]


async def test_a_speak_call_draws_no_tool_row_and_no_action_line(responder, gateway, bus):
    events = aiter(bus.subscribe(ToolCalled, ExchangeRecorded))
    gateway.script("responder", reply("Fine."))
    await responder.start()
    await collect_mind(responder.mind(user_turn("T-1")))
    exchange = await asyncio.wait_for(anext(events), 1.0)
    assert isinstance(exchange, ExchangeRecorded)
    assert not any(line.startswith("[Action]") for line in exchange.lines)


async def test_a_speak_call_neither_marks_the_reply_as_acting_nor_gives_it_the_tool_outcome(
    responder, gateway
):
    gateway.script("responder", [*speak("Fine. "), Hold()])
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.speech_waiting)
    assert (started.acted, started.outcome) == (False, "words")


async def test_the_fork_repeats_every_message_after_its_anchor(responder, gateway, bus):
    gateway.script("responder", [*speak("Fine. "), Hold()], [*speak("Fine. "), Hold()])
    gateway.script("responder", reply("Done."))
    await responder.start()
    gateway.sessions[0].point = ("s-1", "u-0")
    first = await listen(responder, "How are")
    await until(lambda: first.speech_waiting)
    second = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 11.0)
    await until(lambda: second.speech_waiting)
    assert second.anchor == first.anchor == ("s-1", "u-0")
    assert second.since_anchor == [first.sent, second.sent]
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    third = await responder.listen(heard_run("today", 2.0, 3.0), "U-1", 12.0)
    await until(lambda: third.finished)
    prompt = gateway.sessions[1].prompts[0]
    assert prompt.index("How are") < prompt.index("you") < prompt.index("today")
    assert third.since_anchor == [prompt]


async def test_the_ledger_numbers_on_in_the_session_a_handover_opens(rolling, gateway):
    responder, _ = rolling
    gateway.script("responder", reply_at(150, "Two urns."))
    gateway.script("responder", PRIMED, reply("Three."))
    await responder.start()
    first = responder.job_id
    await collect_mind(responder.mind(user_turn("T-1")))
    await until(lambda: responder.job_id != first)
    assert statuses(responder) == [("S1", "queued")]
    await collect_mind(responder.mind(user_turn("T-2", "And then?")))
    assert statuses(responder) == [("S1", "queued"), ("S2", "queued")]


class FakeReflex:
    """Reflex stand-in that records the words it judges and returns scripted openers."""

    def __init__(self, *openers: str | None):
        self.openers = list(openers)
        self.words: list[str] = []
        self.utterances: list[str] = []

    def opener(self, text: str, utterance_id: str) -> Opener | None:
        """Records `text` and `utterance_id` and returns the next scripted opener."""
        self.words.append(text)
        self.utterances.append(utterance_id)
        line = self.openers.pop(0) if self.openers else None
        return None if line is None else Opener(text=line, label="task_ack", probability=0.99)


async def test_a_listening_reply_queues_the_opener_first_and_the_models_lines_follow(
    responder, gateway
):
    responder._reflex = FakeReflex("On it.")
    gateway.script("responder", reply("Let me look."))
    await responder.start()
    started = await listen(responder, "Check my calendar")
    await until(lambda: started.finished)
    chunks = await collect_mind(
        responder.mind(user_turn("T-1", "Check my calendar", "U-1"), speech_end_ts=10.05)
    )
    assert chunks == ["On it.", "Let me look."]
    assert responder._reflex.words == ["Check my calendar"]
    [injected] = gateway.sessions[0].injected
    assert injected is not None
    assert responder._ledger.text("S1") == "On it."


async def test_a_reply_without_a_reflex_queues_no_opener(responder, gateway):
    gateway.script("responder", reply("Fine."))
    await responder.start()
    started = await listen(responder)
    await until(lambda: started.finished)
    assert gateway.sessions[0].injected == [None]


async def test_a_rewound_draft_drops_its_opener_line_and_the_regrown_draft_asks_again(
    responder, gateway, bus
):
    responder._reflex = FakeReflex("On it.", "Understood.")
    started = await unheard(
        responder, gateway, [[*reply("Fine. ")]], [NOTHING_REPLY, reply("Next.")]
    )
    assert responder._ledger.text("S1") == "On it."
    onset(bus)
    await until(lambda: len(gateway.sessions) == 2)
    again = await responder.listen(heard_run("you", 1.0, 2.0), "U-1", 12.0)
    await until(lambda: again.finished)
    assert started is not again
    assert [line.id for line in responder._ledger.between(0)] == ["S3"]
    assert responder._reflex.words == ["How are", "How are you"]
    assert responder._ledger.text("S3") == "Understood."


async def test_the_reflex_stays_off_once_an_opener_played_until_that_reply_ends(
    responder, gateway, bus
):
    responder._reflex = FakeReflex("On it.", "Noted.", "Gladly.")
    gateway.script("responder", reply("Fine."), reply("Next."), reply("Done."))
    await responder.start()
    first = await listen(responder, "Check this")
    await until(lambda: first.finished)
    played(bus)
    await until(lambda: responder._opener_played)
    second = responder.listen(heard_run("and that"), "U-1", 12.0)
    await until(lambda: len(gateway.sessions[0].prompts) == 2)
    assert (await second) is not first
    assert responder._reflex.words == ["Check this"]
    assert await collect_mind(
        responder.mind(user_turn("T-1", "Check this and that", "U-1"), speech_end_ts=12.05)
    ) == ["Next."]
    assert not responder._opener_played
    third = responder.listen(heard_run("Thank you", 20.0, 21.0), "U-2", 21.0)
    await until(lambda: len(gateway.sessions[0].prompts) == 3)
    assert (await third) is not first
    assert responder._reflex.words == ["Check this", "Thank you"]


async def test_a_typed_line_resent_after_an_append_failure_runs_no_reflex(responder, gateway):
    responder._reflex = FakeReflex("On it.", "Noted.")
    gateway.script("responder", [ToolStarted(name="mcp__jarvis__note"), Hold()], reply("Done."))
    await responder.start()
    await listen(responder, THREE)
    session = responder._handover.session
    await until(lambda: session is not None and session.tool_running)
    calls = len(responder._reflex.words)

    async def refuse(prompt: str):
        raise RuntimeError("append refused")

    gateway.sessions[0].append = refuse  # type: ignore[method-assign]
    typed = turn(
        "T-2", "C-1", time.time(), "And also this.", speaker="user", channel="text",
        was_interrupted=False,
    )
    stream = asyncio.create_task(collect_mind(responder.mind(typed)))
    await until(lambda: len(gateway.sessions[0].prompts) == 2 or len(gateway.sessions) == 2)
    assert len(responder._reflex.words) == calls
    stream.cancel()
    await asyncio.gather(stream, return_exceptions=True)
    await responder.interrupt()
