import asyncio
import time

import pytest
from loguru import logger

from jarvis.brain.aside_validator import AsideValidator
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import PRIME, Responder
from jarvis.brain.thinking_narrator import ThinkingNarrator
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import ConversationEnded, FinalTranscript, ResponderPort, Token
from jarvis.memory import MemoryStore
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from tests.brain.fakes import FakeTasks, same_shape
from tests.contracts.samples import SPEECH_PROPOSAL
from tests.fakes import FakeClaudeGateway
from tests.memory.samples import turn
from tests.personality.samples import rule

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


class FakeSummarizer:
    """`ConversationSummarizer` stand-in that records each call and waits for `release`.

    Each call answers "summary <n>", or raises while `fail` is set.
    """

    def __init__(self):
        self.calls: list[tuple[str | None, list[str], str]] = []
        self.release = asyncio.Event()
        self.release.set()
        self.fail = False

    async def summarize(self, summary: str | None, lines: list[str], job_id: str) -> str:
        """Records the call and returns the numbered summary once released."""
        self.calls.append((summary, list(lines), job_id))
        await self.release.wait()
        if self.fail:
            raise RuntimeError("summary pass failed")
        return f"summary {len(self.calls)}"


def windowed(config: JarvisConfig) -> JarvisConfig:
    responder = config.responder.model_copy(
        update={"carry_verbatim": 15, "handover_at": 100, "force_at": 200, "context_window": 1000}
    )
    return config.model_copy(update={"responder": responder})


async def until(condition):
    async with asyncio.timeout(2.0):
        while not condition():
            await asyncio.sleep(0.01)


VOICE = "- I say actually when I change course."


async def voice() -> str:
    return VOICE


class FakeRouter:
    """Bridge stand-in whose `social` line is the whole reply to a social turn."""

    def __init__(self, social: str | None = None):
        self.social = social

    def answered(self, line: str | None) -> bool:
        """Returns whether `line` is the social line."""
        return line is not None and line == self.social


def make_responder(
    gateway,
    context,
    tasks,
    config,
    bus,
    memory,
    owner: str = "Denis",
    summarizer=None,
    router: FakeRouter | None = None,
):
    holder = []
    run_dir = config.paths.data_dir / "run"
    narrating = config.narrator.model_copy(update={"aside_gap_s": 1e-6, "min_gap_s": 1e-6})
    narrator = ThinkingNarrator(
        gateway,
        narrating,
        AsideValidator(narrating.min_words, narrating.max_words, owner),
        voice,
        lambda: False,
        run_dir / "narrator.md",
        run_dir / "bridge",
        owner,
    )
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
    )
    cwd = config.paths.data_dir / "run" / "responder"
    summarizer = summarizer or FakeSummarizer()
    holder.append(
        Responder(
            gateway,
            context,
            tools,
            summarizer,
            narrator,
            router or FakeRouter(),
            HearingNotes(bus, config.audio.unsure_confidence),
            config.responder,
            bus,
            cwd,
            owner,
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


def test_responder_satisfies_responder_port():
    assert same_shape(Responder, ResponderPort, ["respond", "deliver", "interrupt"])


async def test_options_match_the_responder_row(responder, gateway, config):
    gateway.script("responder")
    await responder.start()
    [options] = gateway.opens
    assert config.claude.roles["responder"] == "opus"
    assert options["role"] == "responder"
    assert options["effort"] == "medium"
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
    assert options.get("stateless", False) is False
    assert options["cwd"].is_dir()


async def test_respond_streams_deltas_after_the_bridge_prefix(responder, gateway, memory):
    [principle] = await memory.memories.apply(
        [rule("Stop when the content is done.")], "lessons", "S-1"
    )
    gateway.script("responder", reply("I am ", "well."))
    await responder.start()
    chunks = await collect(responder.respond(user_turn(), "Right, good question."))
    assert chunks == ["I am ", "well."]
    [prompt] = gateway.sessions[0].prompts
    assert prompt == "Already said aloud: Right, good question. Continue from it.\n\nHow are you?"
    assert responder.last_injected_ids == [principle]
    assert responder.origin == ("C-1", "T-1")
    assert responder.last_result == RESULT
    context = await gateway.opens[0]["prompt_context"]()
    assert context.startswith("<jarvis-context>\n[time] ")


async def test_respond_without_bridge_sends_the_user_text(responder, gateway):
    gateway.script("responder", reply("Fine."))
    await responder.start()
    await collect(responder.respond(user_turn(), None))
    assert gateway.sessions[0].prompts == ["How are you?"]


async def test_two_concurrent_responds_run_one_after_the_other(responder, gateway):
    gateway.script("responder", reply("a1 ", "a2 ", "a3"), reply("b1 ", "b2"))
    await responder.start()
    order: list[str] = []

    async def consume(turn_id: str):
        async for chunk in responder.respond(user_turn(turn_id), None):
            order.append(chunk)

    await asyncio.gather(consume("T-1"), consume("T-2"))
    assert order == ["a1 ", "a2 ", "a3", "b1 ", "b2"]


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
    chunks = await collect(responder.respond(user_turn(), None))
    assert len(gateway.opens) == 2
    assert gateway.sessions[0].closed
    assert chunks == ["Fresh."]
    assert gateway.sessions[1].prompts == ["How are you?"]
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
    chunks = await collect(responder.respond(user_turn(), None))
    assert gateway.sessions[0].closed
    assert len(gateway.opens) == 3
    assert chunks == ["Fresh."]
    assert gateway.sessions[1].prompts == ["How are you?"]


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
    stream = responder.respond(user_turn(), None)
    first = await anext(stream)
    await responder.interrupt()
    rest = await collect(stream)
    assert first == "w0 "
    assert len(rest) < 9
    assert gateway.sessions[0].interrupts == 1


async def test_an_error_result_without_text_raises(responder, gateway):
    gateway.script("responder", [RESULT.model_copy(update={"is_error": True})])
    await responder.start()
    with pytest.raises(RuntimeError, match="ended without an answer"):
        await collect(responder.respond(user_turn(), "Hm, the urns."))


async def test_an_interrupted_reply_without_text_ends_quietly(responder, gateway):
    gateway.script("responder", [ThinkingStarted(), *SETTLE * 300, *reply("Late.")])
    await responder.start()
    reading = asyncio.create_task(collect(responder.respond(user_turn(), None)))
    await until(lambda: gateway.sessions[0].prompts)
    await responder.interrupt()
    assert await reading == []


async def test_deliver_tells_denis_through_the_same_session(responder, gateway):
    gateway.script("responder", reply("By the way, ", "the page changed."))
    await responder.start()
    proposal = SPEECH_PROPOSAL.model_copy(
        update={"instruction": "Say the Ellsberg page changed.", "text": None}
    )
    chunks = await collect(responder.deliver(proposal))
    assert chunks == ["By the way, ", "the page changed."]
    assert gateway.sessions[0].prompts == ["Tell Denis now: Say the Ellsberg page changed."]
    assert await gateway.opens[0]["prompt_context"]() == ""


async def test_deliver_names_the_configured_owner(gateway, context, tasks, config, bus, memory):
    responder = make_responder(gateway, context, tasks, config, bus, memory, owner="Theo")
    gateway.script("responder", reply("The page changed."))
    await responder.start()
    proposal = SPEECH_PROPOSAL.model_copy(update={"instruction": "Say it.", "text": None})
    await collect(responder.deliver(proposal))
    await responder.close()
    assert gateway.sessions[0].prompts == ["Tell Theo now: Say it."]


async def test_humour_tags_of_the_raw_reply_become_the_last_humour_types(responder, gateway):
    gateway.script(
        "responder",
        reply("That is a ⟨h: ", "deadpan_number⟩ tiny premium."),
        reply("No joke here ⟨h:pun⟩."),
    )
    await responder.start()
    chunks = await collect(responder.respond(user_turn(), None))
    assert "".join(chunks) == "That is a ⟨h: deadpan_number⟩ tiny premium."
    assert responder.last_humour_types == ["deadpan_number"]
    await collect(responder.respond(user_turn("T-2"), None))
    assert responder.last_humour_types == []


async def test_a_reply_naming_internals_is_logged_with_its_turn(responder, gateway):
    gateway.script(
        "responder",
        reply("The lessons consolidator saved it ", "under K-01ARZ3NDEKTSV4RRFFQ69G5FAV."),
        reply("I'll look into that."),
    )
    await responder.start()
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    await collect(responder.respond(user_turn("T-7"), None))
    await collect(responder.respond(user_turn("T-8"), None))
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
    chunks = await collect(responder.respond(user_turn("T-3", garbled), None))
    logger.remove(sink)
    system = gateway.opens[0]["system_prompt"].read_text()
    hearing = system.split("## Hearing\n", 1)[1].split("\n## ", 1)[0]
    assert '"I didn\'t quite catch that"' in hearing
    assert '"you said what about' in hearing
    assert gateway.sessions[0].prompts == [garbled]
    assert "".join(chunks) == repair
    assert warnings == []


async def test_remember_during_a_turn_saves_under_the_session_job_id(responder, gateway, memory):
    gateway.script("responder", reply("I'll remember that."))
    await responder.start()
    await memory.conversations.open("C-1", time.time() - 60)
    user = user_turn("T-1", "Remember that I prefer the answer first.")
    await memory.turns.append(user)
    await collect(responder.respond(user, None))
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
async def rolling(gateway, context, tasks, config, bus, memory):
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
    await collect(responder.respond(user_turn(), None))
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
    await collect(responder.respond(user_turn("T-1"), None))
    await collect(responder.respond(user_turn("T-2", ELLSBERG), None))
    await until(lambda: responder.job_id == gateway.opens[-1]["job_id"] != first)
    assert summarizer.calls == [(None, ["Denis: How are you?", "Jarvis: Fine."], first)]
    assert conversation_section(gateway.opens[1]) == (
        "You are in the middle of a conversation with Denis; the next message continues it.\n"
        "Earlier, in summary:\nsummary 1\n"
        "Most recently, word for word:\nDenis: What about the Ellsberg paper?\nJarvis: Two urns.\n"
    )
    assert gateway.sessions[1].prompts == [PRIME]
    await until(lambda: gateway.sessions[0].closed)
    chunks = await collect(responder.respond(user_turn("T-3", "And the colours?"), None))
    assert chunks == ["Three colours."]
    assert gateway.sessions[1].prompts[1] == "And the colours?"
    assert responder.context_tokens == 60
    second = responder.job_id
    await collect(responder.respond(user_turn("T-4", "Which is riskier?"), None))
    await until(lambda: len(gateway.opens) == 3 and responder.job_id != second)
    assert summarizer.calls[1] == (
        "summary 1",
        [
            "Denis: What about the Ellsberg paper?",
            "Jarvis: Two urns.",
            "Denis: And the colours?",
            "Jarvis: Three colours.",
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
    await collect(responder.respond(user_turn("T-1"), None))
    summarizer.release.clear()
    await collect(responder.respond(user_turn("T-2", ELLSBERG), None))
    stream = responder.respond(user_turn("T-3", "Go on."), None)
    head = await anext(stream)
    summarizer.release.set()
    await until(lambda: len(gateway.sessions) == 2 and gateway.sessions[1].prompts == [PRIME])
    await asyncio.sleep(0.05)
    assert responder.job_id == first
    assert not gateway.sessions[0].closed
    rest = await collect(stream)
    assert [head, *rest] == ["w0 ", "w1 ", "w2"]
    assert gateway.sessions[0].interrupts == 0
    await until(lambda: responder.job_id == gateway.opens[1]["job_id"])
    assert await collect(responder.respond(user_turn("T-4", "And then?"), None)) == ["Done."]
    assert gateway.sessions[1].prompts[1] == (
        "Before this message, the conversation went on:\nDenis: Go on.\nJarvis: w0 w1 w2\n\n"
        "And then?"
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
    await collect(responder.respond(user_turn("T-1", LONG), None))
    await collect(responder.respond(user_turn("T-2", ELLSBERG), None))
    await until(lambda: len(gateway.opens) == 2 and responder.job_id != first)
    logger.remove(sink)
    assert summarizer.calls == [(None, [f"Denis: {LONG}"], first)]
    assert conversation_section(gateway.opens[1]) == (
        "You are in the middle of a conversation with Denis; the next message continues it.\n"
        "Most recently, word for word:\nDenis: What about the Ellsberg paper?\nJarvis: Two urns.\n"
    )
    assert any(
        "carries 2 lines and leaves 2 earlier lines unsummarised" in line for line in warnings
    )
    assert await collect(responder.respond(user_turn("T-3", "Go on."), None)) == ["Done."]


async def test_a_failed_handover_keeps_the_session_and_retries_on_the_next_reply(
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
    await collect(responder.respond(user_turn("T-1", LONG), None))
    await until(lambda: errors)
    await collect(responder.respond(user_turn("T-2"), None))
    await until(lambda: len(errors) == 2)
    logger.remove(sink)
    assert responder.job_id == first
    assert len(gateway.opens) == 1
    assert len(summarizer.calls) == 2
    assert all("the session stays" in error for error in errors)
    await collect(responder.respond(user_turn("T-3", ELLSBERG), None))
    await until(lambda: len(gateway.opens) == 2 and responder.job_id == gateway.opens[1]["job_id"])
    assert len(summarizer.calls) == 2
    assert "Earlier, in summary" not in conversation_section(gateway.opens[1])


THOUGHT = "I'm recalling how maxmin preferences create a kink at zero holding of an asset. " * 2
ASIDE = "Right, the kink at the origin is the part."


def final_transcript(text: str, unsure: dict[str, float]) -> FinalTranscript:
    tokens = [
        Token(text=f" {word}", start_ts=0.0, end_ts=0.1, confidence=unsure.get(word, 0.95))
        for word in text.split()
    ]
    return FinalTranscript(
        ts=0.0,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=[],
        tokens=tokens,
        corrections=[],
        t_start=0.0,
        t_end=1.0,
        mean_confidence=0.9,
    )
SETTLE = [ThinkingDelta(text="")] * 30


def thinking_reply(tokens: int, *texts: str) -> list:
    opening = [ThinkingStarted(), ThinkingDelta(text=THOUGHT + "\n\n")]
    return [*opening, *SETTLE, *reply_at(tokens, *texts)]


def opened(gateway: FakeClaudeGateway, matches):
    return next(
        session
        for options, session in zip(gateway.opens, gateway.sessions, strict=True)
        if matches(options)
    )


@pytest.fixture
async def social_responder(gateway, context, tasks, config, bus, memory):
    router = FakeRouter("Hello, Denis.")
    responder = make_responder(gateway, context, tasks, config, bus, memory, router=router)
    yield responder
    await responder.close()


async def test_asides_precede_the_answer_and_reach_the_mind_next_turn(responder, gateway):
    gateway.script("responder", thinking_reply(10, "Partly."), reply("Yes."))
    gateway.script("bridge", [TextDelta(text=ASIDE), RESULT])
    gateway.script("bridge")
    await responder.start()
    chunks = await collect(responder.respond(user_turn("T-1", ELLSBERG), None))
    assert chunks == [f"{ASIDE}\n", "Partly."]
    narrator = opened(gateway, lambda options: options["role"] == "bridge")
    assert narrator.prompts == [
        f"How you talk now:\n{VOICE}\n"
        f'Denis said to you: "{ELLSBERG}"\nSaid aloud so far: nothing yet\n'
        f"What you are thinking now:\n{THOUGHT.strip()}"
    ]
    await collect(responder.respond(user_turn("T-2", "Even with learning?"), None))
    assert gateway.sessions[0].prompts[1] == (
        "Before this message, the conversation went on:\n"
        f"Jarvis, thinking aloud: {ASIDE}\n\nEven with learning?"
    )


async def test_an_easy_turn_without_thinking_opens_no_narrator(responder, gateway):
    gateway.script("responder", reply("Hello, Denis."))
    await responder.start()
    assert await collect(responder.respond(user_turn(), None)) == ["Hello, Denis."]
    assert [o["role"] for o in gateway.opens] == ["responder"]


async def test_a_social_line_answers_the_turn_and_the_mind_reads_it_next_turn(
    social_responder, gateway
):
    gateway.script("responder", reply("Partly."))
    await social_responder.start()
    chunks = await collect(
        social_responder.respond(user_turn("T-1", "hello Jarvis"), "Hello, Denis.")
    )
    assert chunks == []
    assert social_responder.last_injected_ids == []
    assert social_responder.origin == ("C-1", "T-1")
    mind = gateway.sessions[0]
    assert mind.prompts == []
    await collect(social_responder.respond(user_turn("T-2", ELLSBERG), None))
    assert mind.prompts == [
        "Before this message, the conversation went on:\n"
        "Denis: hello Jarvis\nJarvis: Hello, Denis.\n\n"
        f"{ELLSBERG}"
    ]


async def test_a_floor_line_goes_to_the_mind_as_already_said(social_responder, gateway):
    gateway.script("responder", reply("Two urns."))
    await social_responder.start()
    chunks = await collect(social_responder.respond(user_turn("T-1", ELLSBERG), "Hm, Ellsberg."))
    assert chunks == ["Two urns."]
    assert gateway.sessions[0].prompts == [
        f"Already said aloud: Hm, Ellsberg. Continue from it.\n\n{ELLSBERG}"
    ]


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
    await collect(responder.respond(user_turn("T-1", ELLSBERG), None))
    await collect(responder.respond(user_turn("T-2", "And then?"), None))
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
    await collect(responder.respond(user_turn("T-1", text), None))
    listening.cancel()
    context = gateway.opens[0]["prompt_context"]
    assert '[hearing] heard poorly: "transcriptsage"' in await context()


async def test_a_thinking_turn_at_handover_at_hands_the_mind_over_with_its_asides(
    rolling, gateway
):
    responder, summarizer = rolling
    gateway.script("responder", thinking_reply(150, "Two urns."))
    gateway.script("bridge", [TextDelta(text=ASIDE), RESULT])
    gateway.script("bridge")
    gateway.script("responder", PRIMED, reply("Done."))
    await responder.start()
    first = responder.job_id
    await collect(responder.respond(user_turn("T-1", ELLSBERG), None))
    await until(lambda: responder.job_id != first)
    assert summarizer.calls == [
        (None, [f"Denis: {ELLSBERG}", f"Jarvis, thinking aloud: {ASIDE}"], first)
    ]
    mind = opened(gateway, lambda options: options["job_id"] == responder.job_id)
    assert mind.prompts == [PRIME]
    assert await collect(responder.respond(user_turn("T-2", "Go on."), None)) == ["Done."]
    assert mind.prompts[1] == "Go on."
