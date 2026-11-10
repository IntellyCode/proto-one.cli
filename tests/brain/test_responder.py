import asyncio
import time

import pytest
from claude_agent_sdk import CLIConnectionError, ProcessError
from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import PRIME, Responder
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    AnswerUnit,
    ConversationEnded,
    FinalTranscript,
    Person,
    ResponderPort,
    ThinkingParagraph,
    Token,
    Word,
)
from jarvis.memory import MemoryStore
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.sleep.core_pass import CorePass
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.voice import rolling_handover
from tests.brain.fakes import FakeTasks, same_shape
from tests.contracts.samples import SPEECH_PROPOSAL
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail, RunTool
from tests.fakes.owner import owner as named_owner
from tests.memory.samples import turn
from tests.personality.samples import memory as memory_op
from tests.personality.samples import rule
from tests.turns.fakes import FakePeople, label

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
    """`VoicePort` stand-in for responder tests that read the mind directly."""

    last_humour_types: list[str] = []
    connection_trouble = False

    async def speak(self, opener, turn, mind_events):
        """Refuses a call; the responder tests read the mind directly."""
        raise NotImplementedError

    def connection_line(self) -> str:
        """Returns the connection-trouble line."""
        return "The connection dropped."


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
        listening=listening,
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
            bus,
            cwd,
            named_owner(owner),
            voice=StubVoice(),
            speakers=speakers,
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
    return [event.text async for event in stream if isinstance(event, AnswerUnit)]


def test_responder_satisfies_responder_port():
    assert same_shape(Responder, ResponderPort, ["mind", "deliver", "interrupt"])


async def test_options_match_the_responder_row(responder, gateway, config):
    gateway.script("responder")
    await responder.start()
    [options] = gateway.opens
    assert config.claude.roles["responder"] == "sonnet"
    assert options["role"] == "responder"
    assert options["effort"] == "high"
    assert options["max_turns"] == 4
    assert options["thinking"] == "adaptive"
    assert options["auto_compact"] is False
    assert options["partial"] is True
    assert options["cwd"] == config.paths.data_dir / "run" / "responder"
    assert options["mcp_tools"] == [
        "start_task",
        "task_status",
        "cancel_task",
        "recall_deep",
        "remember",
    ]
    assert responder.job_id == options["job_id"]
    assert options["system_prompt"].parent == config.paths.data_dir / "run" / "responder"
    assert options["prompt_context"] is not None
    assert options.get("tools", ()) == ()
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


async def test_mind_yields_complete_sentences_and_thinking_paragraphs(responder, gateway):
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
    assert events == [
        ThinkingParagraph(text="Checking the task list.\n\n"),
        AnswerUnit(text="All quiet. "),
        AnswerUnit(text="Two urns."),
    ]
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
async def test_deliver_speaks_the_connection_line_when_the_open_fails(
    responder, gateway, error
):
    async def unreachable(*args, **kwargs):
        raise error

    gateway.open = unreachable
    proposal = SPEECH_PROPOSAL.model_copy(
        update={"instruction": "Say the page changed.", "text": None}
    )
    assert await collect(responder.deliver(proposal)) == ["The connection dropped."]


async def test_deliver_tells_denis_through_the_same_session(responder, gateway):
    gateway.script("responder", reply("By the way, ", "the page changed."))
    await responder.start()
    proposal = SPEECH_PROPOSAL.model_copy(
        update={"instruction": "Say the Ellsberg page changed.", "text": None}
    )
    chunks = await collect(responder.deliver(proposal))
    assert chunks == ["By the way, the page changed."]
    assert gateway.sessions[0].prompts == [
        "[Intent]: Tell Denis now: Say the Ellsberg page changed."
    ]
    assert await gateway.opens[0]["prompt_context"]() == ""


async def test_deliver_names_the_configured_owner(gateway, context, tasks, config, bus, memory):
    responder = make_responder(gateway, context, tasks, config, bus, memory, owner="Theo")
    gateway.script("responder", reply("The page changed."))
    await responder.start()
    proposal = SPEECH_PROPOSAL.model_copy(update={"instruction": "Say it.", "text": None})
    await collect(responder.deliver(proposal))
    await responder.close()
    assert gateway.sessions[0].prompts == ["[Intent]: Tell Theo now: Say it."]


async def test_a_reply_naming_internals_is_logged_with_its_turn(responder, gateway):
    gateway.script(
        "responder",
        reply("The lessons consolidator saved it ", "under K-01ARZ3NDEKTSV4RRFFQ69G5FAV."),
        reply("I'll look into that."),
    )
    await responder.start()
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    await collect_mind(responder.mind(user_turn("T-7")))
    await collect_mind(responder.mind(user_turn("T-8")))
    logger.remove(sink)
    assert len(warnings) == 2
    assert all("Reply to T-7 names its internals" in warning for warning in warnings)
    assert "'consolidator'" in warnings[0] and "'K-01ARZ3NDEKTSV4RRFFQ69G5FAV'" in warnings[1]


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
    await asyncio.sleep(0.05)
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
    await asyncio.sleep(0.05)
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
    await asyncio.sleep(0.05)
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


async def test_a_prepared_context_answers_the_turn_of_its_conversation(
    responder, gateway, context, monkeypatch
):
    calls = []
    real = context.for_turn

    async def for_turn(conversation_id, text, channel, before, exclude):
        calls.append((conversation_id, text, channel))
        return await real(conversation_id, text, channel, before, exclude)

    monkeypatch.setattr(context, "for_turn", for_turn)
    gateway.script("responder", reply("Two urns."), reply("Yes."))
    await responder.start()
    responder.prepare("C-1", "what about the ellsberg")
    await collect_mind(responder.mind(user_turn("T-1", ELLSBERG)))
    await collect_mind(responder.mind(user_turn("T-2", "And then?")))
    assert calls == [("C-1", "what about the ellsberg", "voice"), ("C-1", "And then?", "voice")]


async def test_words_heard_poorly_join_the_context(responder, gateway, bus):
    gateway.script("responder", reply("Yes, clearly."))
    await responder.start()
    notes = responder._hearing
    listening = asyncio.create_task(notes.run())
    await asyncio.sleep(0)
    text = "Oh this is transcriptsage now. Can you hear me?"
    bus.publish(final_transcript(text, {"transcriptsage": 0.3}))
    await asyncio.sleep(0.01)
    spoken = user_turn("T-1", text).model_copy(update={"utterance_id": "U-1"})
    await collect_mind(responder.mind(spoken))
    listening.cancel()
    context = gateway.opens[0]["prompt_context"]
    assert (await context()).endswith('\n[Hearing]: heard poorly: "transcriptsage"')
