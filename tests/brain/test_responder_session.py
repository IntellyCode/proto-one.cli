import asyncio
import uuid

import pytest
from loguru import logger

from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder_session import SPEAK_TOOL, ResponderSession
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.brain.turn_context import TurnContext
from jarvis.config import JarvisConfig
from jarvis.contracts import AnswerUnit
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_input_delta import ToolInputDelta
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import CallTool, Fail, Hold, Pause, SlowTool
from tests.fakes.speak_call import speak

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)


async def always_cleared() -> bool:
    return True


@pytest.fixture
def tools() -> JarvisTools:
    return JarvisTools(lambda name, args, result: None, tool_timeout_s=60.0)


async def opened(
    gateway: FakeClaudeGateway,
    tools: JarvisTools,
    config: JarvisConfig,
    tmp_path,
    read_files: bool = True,
    cleared=None,
    on_action=lambda name, args, result: None,
    on_call=lambda call: None,
    on_outcome=lambda outcome: None,
    on_received=lambda: None,
    ledger: SpeechLedger | None = None,
):
    session = ResponderSession(
        gateway,
        tools,
        ledger or SpeechLedger(),
        config.responder.model_copy(update={"read_files": read_files}),
        settings=tmp_path / "read.settings.json",
        cwd=tmp_path,
        job_id="responder-1",
        on_tool=lambda name: None,
        on_tool_done=lambda: None,
        cleared=cleared or always_cleared,
        on_action=on_action,
        on_call=on_call,
        on_outcome=on_outcome,
        on_received=on_received,
        plugins=[],
    )
    await session.open(SessionPrompt(path=tmp_path / "prompt.md"))
    return session


@pytest.fixture
async def session(gateway: FakeClaudeGateway, tools: JarvisTools, config: JarvisConfig, tmp_path):
    gateway.script(
        "responder",
        [
            ThinkingStarted(),
            ThinkingDelta(text="Checking the calendar.\n\n"),
            *speak("I'll look. ", "Checking"),
            ToolStarted(name="mcp__jarvis__calendar_events"),
            ToolCall(name="mcp__jarvis__calendar_events", input={}),
            *speak("All ", "quiet."),
            RESULT,
        ],
    )
    return await opened(gateway, tools, config, tmp_path)


def fragment(partial_json: str) -> ToolInputDelta:
    """Returns an input fragment of the `speak` call `opening()` starts."""
    return ToolInputDelta(name=SPEAK_TOOL, tool_use_id="toolu-open", partial_json=partial_json)


def opening(call_id: str = "toolu-open") -> list:
    """Returns the start of a `speak` call whose text begins in the next fragment."""
    return [
        ToolStarted(name=SPEAK_TOOL, tool_use_id=call_id),
        fragment('{"text": "'),
    ]


async def test_open_passes_the_responder_options(session, gateway, tools, tmp_path, config):
    [options] = gateway.opens
    assert options["role"] == "responder"
    assert options["effort"] == config.responder.effort
    assert options["job_id"] == "responder-1"
    assert options["system_prompt"] == tmp_path / "prompt.md"
    assert options["cwd"] == tmp_path
    assert options["thinking"] == config.responder.thinking
    assert options["toolset"] is tools


async def test_the_session_holds_the_read_tools_over_its_folder(session, gateway, tmp_path):
    [options] = gateway.opens
    assert options["read_files"] is True
    assert options["add_dirs"] == []
    assert options["settings"] == tmp_path / "read.settings.json"


async def test_read_files_off_opens_without_the_read_tools(gateway, tools, config, tmp_path):
    gateway.script("responder", [RESULT])
    await opened(gateway, tools, config, tmp_path, read_files=False)
    [options] = gateway.opens
    assert options["read_files"] is False


async def test_stream_yields_answer_sentences_and_releases_the_text_before_a_tool(session, gateway):
    context = TurnContext(text="<jarvis-context>\n[time] Now\n</jarvis-context>", injected_ids=[])
    events = [event async for event in session.stream("Anything running?", context)]
    assert events == [
        AnswerUnit(text="I'll look. ", speech_id="S1"),
        AnswerUnit(text="Checking\n\n", speech_id="S1"),
        AnswerUnit(text="All quiet.\n\n", speech_id="S2"),
    ]
    assert session.result == RESULT
    assert gateway.sessions[0].prompts == ["Anything running?"]
    assert await gateway.opens[0]["prompt_context"]() == context.text


async def test_the_first_text_logs_the_first_token_time_once(session):
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]))
    context = TurnContext(text="", injected_ids=[])
    [event async for event in session.stream("Anything running?", context)]
    logger.remove(sink)
    assert len([line for line in lines if line.startswith("Responder first token:")]) == 1


async def test_a_query_logs_its_first_event_and_each_released_sentence(session):
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]))
    context = TurnContext(text="", injected_ids=[])
    events = [event async for event in session.stream("Anything running?", context)]
    logger.remove(sink)
    assert len([line for line in lines if line.startswith("Responder first event:")]) == 1
    released = [line for line in lines if line.startswith("Sentence released:")]
    assert len(released) == len(events)
    assert released[0].startswith(f"Sentence released: session={session.session_id} index=0 ")


async def test_each_speak_line_logs_its_text_with_its_id(session):
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]))
    [event async for event in session.stream("Anything running?", TurnContext(text=""))]
    logger.remove(sink)
    texts = [line for line in lines if line.startswith("Speech text:")]
    assert texts == [
        f'Speech text: session={session.session_id} line=S1 text="I\'ll look. Checking"',
        f"Speech text: session={session.session_id} line=S2 text='All quiet.'",
    ]


async def test_an_interrupted_stream_ends_without_the_rest_of_its_answer(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [
            *opening(),
            fragment("First sentence. Second"),
            Hold(),
        ],
        [*speak("Again."), RESULT],
    )
    session = await opened(gateway, tools, config, tmp_path)
    events = []

    async def run():
        async for event in session.stream("Go.", TurnContext(text="", injected_ids=[])):
            events.append(event)
            if len(events) == 1:
                await session.interrupt()

    await asyncio.wait_for(run(), 2.0)
    assert events == [AnswerUnit(text="First sentence. ", speech_id="S1")]
    empty = TurnContext(text="", injected_ids=[])
    again = [event async for event in session.stream("Next.", empty)]
    assert again == [AnswerUnit(text="Again.\n\n", speech_id="S2")]


async def test_on_received_fires_once_at_the_first_model_event_of_a_query(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [ThinkingStarted(), ThinkingDelta(text="Thinking."), *speak("Fine. "), RESULT],
    )
    heard: list[str] = []
    session = await opened(
        gateway,
        tools,
        config,
        tmp_path,
        on_received=lambda: heard.append("received"),
    )
    async for unit in session.stream("Go.", TurnContext(text="", injected_ids=[])):
        heard.append(unit.text)
    assert heard[0] == "received"
    assert heard.count("received") == 1


async def test_the_session_opens_with_the_commit_gate_over_its_cleared_callback(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [*speak("Fine. "), RESULT])
    verdicts = []

    async def cleared() -> bool:
        verdicts.append("asked")
        return True

    await opened(gateway, tools, config, tmp_path, cleared=cleared)
    assert await gateway.opens[0]["gate"]("t-1") is True
    assert verdicts == ["asked"]


async def test_discard_closes_the_session_and_deletes_its_transcript(
    gateway: FakeClaudeGateway, tools: JarvisTools, config: JarvisConfig, tmp_path
):
    from claude_agent_sdk._internal.sessions import _canonicalize_path, _get_project_dir

    gateway.script("responder", [])
    session = await opened(gateway, tools, config, tmp_path)
    assert gateway.opens[0]["session_id"] == session.session_id
    folder = _get_project_dir(_canonicalize_path(str(tmp_path)))
    folder.mkdir(parents=True)
    path = folder / f"{session.session_id}.jsonl"
    path.write_text("{}\n")
    await session.discard()
    assert gateway.sessions[0].closed
    assert not path.exists()


async def test_a_built_in_tool_call_reports_its_action_with_its_result(
    gateway, tools, config, tmp_path
):
    actions = []
    gateway.script(
        "responder",
        [
            ToolStarted(name="WebSearch"),
            ToolCall(name="WebSearch", input={"query": "tum"}, id="t-1"),
            ToolOutcome(tool_use_id="t-1", text="first hit", is_error=False),
            RESULT,
        ],
    )
    session = await opened(
        gateway, tools, config, tmp_path, on_action=lambda *action: actions.append(action)
    )
    [_ async for _ in session.stream("search", TurnContext(text="ctx", injected_ids=[]))]
    assert actions == [("WebSearch", {"query": "tum"}, "first hit")]


async def test_a_jarvis_tool_call_leaves_its_action_to_the_tools(gateway, tools, config, tmp_path):
    actions = []
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__calendar_events"),
            ToolCall(name="mcp__jarvis__calendar_events", input={}, id="t-1"),
            ToolOutcome(tool_use_id="t-1", text="quiet", is_error=False),
            RESULT,
        ],
    )
    session = await opened(
        gateway, tools, config, tmp_path, on_action=lambda *action: actions.append(action)
    )
    [_ async for _ in session.stream("calendar", TurnContext(text="ctx", injected_ids=[]))]
    assert actions == []


async def test_each_main_thread_call_reaches_on_call_then_on_outcome_in_order(
    gateway, tools, config, tmp_path
):
    seen = []
    gateway.script(
        "responder",
        [
            ToolStarted(name="mcp__jarvis__note"),
            ToolCall(name="mcp__jarvis__note", input={}, id="t-1"),
            TextDelta(text="Wait. "),
            ToolOutcome(tool_use_id="t-1", text="saved", is_error=False),
            ToolCall(name="Bash", input={}, id="t-2", agent="a-1"),
            ToolOutcome(tool_use_id="t-2", text="agent", is_error=False, agent="a-1"),
            RESULT,
        ],
    )
    session = await opened(
        gateway,
        tools,
        config,
        tmp_path,
        on_call=lambda call: seen.append(("call", call.id)),
        on_outcome=lambda outcome: seen.append(("outcome", outcome.tool_use_id)),
    )
    [_ async for _ in session.stream("note", TurnContext(text="ctx", injected_ids=[]))]
    assert seen == [("call", "t-1"), ("outcome", "t-1")]


async def test_an_outcome_after_a_cut_still_reaches_on_outcome(gateway, tools, config, tmp_path):
    seen = []
    gateway.script(
        "responder",
        [
            ToolCall(name="Bash", input={}, id="t-1"),
            TextDelta(text="Later. "),
            ToolOutcome(tool_use_id="t-1", text="done", is_error=False),
            RESULT,
        ],
    )
    holder = []
    session = await opened(
        gateway,
        tools,
        config,
        tmp_path,
        on_call=lambda call: setattr(holder[0], "_cut", True),
        on_outcome=lambda outcome: seen.append(outcome.text),
    )
    holder.append(session)
    units = [_ async for _ in session.stream("run", TurnContext(text="ctx", injected_ids=[]))]
    assert units == [] and seen == ["done"]


async def test_a_call_open_when_the_stream_ends_is_answered_as_interrupted(
    gateway, tools, config, tmp_path
):
    seen = []
    gateway.script("responder", [ToolCall(name="Bash", input={}, id="t-1"), RESULT])
    session = await opened(
        gateway, tools, config, tmp_path, on_outcome=lambda outcome: seen.append(outcome)
    )
    [_ async for _ in session.stream("run", TurnContext(text="ctx", injected_ids=[]))]
    assert [(o.tool_use_id, o.text, o.is_error) for o in seen] == [("t-1", "Interrupted", True)]


EMPTY_CONTEXT = TurnContext(text="", injected_ids=[])


async def test_speak_deltas_yield_id_tagged_units_before_the_call_completes(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [
            *opening(),
            fragment("One. Two. Thr"),
            Hold(),
        ],
    )
    session = await opened(gateway, tools, config, tmp_path)
    stream = session.stream("Go.", EMPTY_CONTEXT)
    first = await anext(stream)
    second = await anext(stream)
    assert [first, second] == [
        AnswerUnit(text="One. ", speech_id="S1"),
        AnswerUnit(text="Two. ", speech_id="S1"),
    ]
    await session.interrupt()
    assert [unit async for unit in stream] == []


async def test_a_speak_call_ends_its_last_sentence_in_a_paragraph_break(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [*speak("One. ", "Two. "), RESULT])
    session = await opened(gateway, tools, config, tmp_path)
    units = [unit async for unit in session.stream("Go.", EMPTY_CONTEXT)]
    assert [unit.text for unit in units] == ["One. ", "Two.\n\n"]


async def test_text_outside_speak_yields_no_unit(gateway, tools, config, tmp_path):
    gateway.script(
        "responder", [TextDelta(text="Thinking out "), TextDelta(text="loud. Done."), RESULT]
    )
    session = await opened(gateway, tools, config, tmp_path)
    assert [unit async for unit in session.stream("Go.", EMPTY_CONTEXT)] == []


async def test_nothing_as_plain_text_yields_its_unit(gateway, tools, config, tmp_path):
    gateway.script("responder", [TextDelta(text="<|nothing|>"), RESULT])
    session = await opened(gateway, tools, config, tmp_path)
    units = [unit async for unit in session.stream("Go.", EMPTY_CONTEXT)]
    assert units == [AnswerUnit(text="<|nothing|>")]


async def test_a_speak_call_reaches_none_of_the_tool_callbacks(gateway, tools, config, tmp_path):
    seen = []
    gateway.script("responder", [*speak("Fine. "), RESULT])
    session = await opened(
        gateway,
        tools,
        config,
        tmp_path,
        on_call=lambda call: seen.append("call"),
        on_outcome=lambda outcome: seen.append("outcome"),
    )
    session._on_tool = lambda name: seen.append("tool")
    session._on_tool_done = lambda: seen.append("done")
    [unit async for unit in session.stream("Go.", EMPTY_CONTEXT)]
    assert seen == []
    assert not session.tool_running


async def test_a_query_that_ends_before_its_call_completes_drops_the_line(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [*opening(), fragment("One. Tw"), Hold()],
    )
    ledger = SpeechLedger()
    session = await opened(gateway, tools, config, tmp_path, ledger=ledger)
    stream = session.stream("Go.", EMPTY_CONTEXT)
    await anext(stream)
    await session.interrupt()
    [unit async for unit in stream]
    assert ledger.between(0) == []


async def test_a_line_cut_while_its_call_is_written_logs_its_text_with_its_id(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [*opening(), fragment("One. Tw"), Hold()])
    session = await opened(gateway, tools, config, tmp_path)
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}", level="DEBUG")
    stream = session.stream("Go.", EMPTY_CONTEXT)
    await anext(stream)
    await session.interrupt()
    [unit async for unit in stream]
    logger.remove(sink)
    assert any("line=S1 cut text='One. Tw'" in line for line in lines)


async def test_the_last_sentence_leaves_when_the_text_closes_before_the_call_completes(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [*opening(), fragment("One. Two."), fragment('"}'), Hold()])
    session = await opened(gateway, tools, config, tmp_path)
    stream = session.stream("Go.", EMPTY_CONTEXT)
    assert [await anext(stream), await anext(stream)] == [
        AnswerUnit(text="One. ", speech_id="S1"),
        AnswerUnit(text="Two.\n\n", speech_id="S1"),
    ]
    await session.interrupt()
    assert [unit async for unit in stream] == []


async def test_two_speak_calls_in_one_message_keep_their_own_text(gateway, tools, config, tmp_path):
    first, second = speak("Alpha one. Alpha two."), speak("Beta one.")
    gateway.script("responder", [*first[:-2], *second[:-2], first[-2], second[-2], RESULT])
    session = await opened(gateway, tools, config, tmp_path)
    units = [unit async for unit in session.stream("Go.", EMPTY_CONTEXT)]
    assert [(unit.speech_id, unit.text) for unit in units] == [
        ("S1", "Alpha one. "),
        ("S1", "Alpha two.\n\n"),
        ("S2", "Beta one.\n\n"),
    ]


async def test_plain_text_beside_nothing_yields_the_bare_token_alone(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [TextDelta(text="He is talking to Laya. <|nothing|>"), RESULT])
    session = await opened(gateway, tools, config, tmp_path)
    units = [unit async for unit in session.stream("Go.", EMPTY_CONTEXT)]
    assert units == [AnswerUnit(text="<|nothing|>")]


async def test_an_opener_streams_first_and_the_models_sentences_follow(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [*speak("Let me look. "), RESULT])
    ledger = SpeechLedger()
    session = await opened(gateway, tools, config, tmp_path, ledger=ledger)
    units = [unit async for unit in session.stream("Go.", EMPTY_CONTEXT, opener="On it.")]
    assert units == [
        AnswerUnit(text="On it.\n\n", speech_id="S1", opener=True),
        AnswerUnit(text="Let me look.\n\n", speech_id="S2"),
    ]
    assert [line.text for line in ledger.between(0)] == ["On it.", "Let me look. "]


async def test_an_opener_goes_to_the_session_as_a_queued_speak_call_and_its_result(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [*speak("Fine. "), RESULT])
    session = await opened(gateway, tools, config, tmp_path)
    [unit async for unit in session.stream("Go.", EMPTY_CONTEXT, opener="Here.")]
    [injected] = gateway.sessions[0].injected
    call, result = injected
    [use] = call["message"]["content"]
    [answer] = result["message"]["content"]
    assert (call["type"], use["type"], use["name"], use["input"]) == (
        "assistant",
        "tool_use",
        SPEAK_TOOL,
        {"text": "Here."},
    )
    assert use["id"].startswith("toolu_")
    assert (result["type"], answer["type"], answer["tool_use_id"], answer["content"]) == (
        "user",
        "tool_result",
        use["id"],
        "queued as S1",
    )


async def test_the_cli_echo_of_the_injected_call_yields_nothing(
    gateway, tools, config, tmp_path, monkeypatch
):
    monkeypatch.setattr("jarvis.brain.responder_session.uuid.uuid4", lambda: uuid.UUID(int=7))
    call_id = "toolu_" + uuid.UUID(int=7).hex[:24]
    gateway.script(
        "responder",
        [
            ToolCall(name=SPEAK_TOOL, input={"text": "Here."}, id=call_id),
            ToolOutcome(tool_use_id=call_id, text="queued as S1", is_error=False),
            *speak("Fine. "),
            RESULT,
        ],
    )
    ledger = SpeechLedger()
    session = await opened(gateway, tools, config, tmp_path, ledger=ledger)
    units = [unit async for unit in session.stream("Go.", EMPTY_CONTEXT, opener="Here.")]
    assert [unit.text for unit in units] == ["Here.\n\n", "Fine.\n\n"]
    assert [line.id for line in ledger.between(0)] == ["S1", "S2"]


async def test_a_stream_without_an_opener_injects_nothing(gateway, tools, config, tmp_path):
    gateway.script("responder", [*speak("Fine. "), RESULT])
    session = await opened(gateway, tools, config, tmp_path)
    [unit async for unit in session.stream("Go.", EMPTY_CONTEXT)]
    assert gateway.sessions[0].injected == [None]


async def test_a_query_that_fails_before_the_cli_accepts_it_yields_no_opener_unit(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [Fail(ConnectionTroubleError("connection dropped"))])
    session = await opened(gateway, tools, config, tmp_path)
    units: list[AnswerUnit] = []
    with pytest.raises(ConnectionTroubleError):
        async for unit in session.stream("Go.", EMPTY_CONTEXT, opener="On it."):
            units.append(unit)
    assert units == []


async def streamed(session: ResponderSession) -> asyncio.Task:
    task = asyncio.create_task(
        _drain(session.stream("go", TurnContext(text="ctx", injected_ids=[])))
    )
    await asyncio.sleep(0.05)
    return task


async def _drain(stream) -> None:
    [_ async for _ in stream]


async def test_interrupt_after_step_waits_for_the_open_call_and_then_interrupts(
    gateway, tools, config, tmp_path
):
    release = asyncio.Event()
    gateway.script(
        "responder", [SlowTool("mcp__jarvis__note", release, id="t-1", uuid="u-1"), Hold()]
    )
    session = await opened(gateway, tools, config, tmp_path)
    task = await streamed(session)
    assert session.tool_running
    interrupt = asyncio.create_task(session.interrupt_after_step(5.0))
    await asyncio.sleep(0.05)
    assert gateway.sessions[0].interrupts == 0
    release.set()
    await asyncio.wait_for(interrupt, 2)
    await asyncio.wait_for(task, 2)
    assert gateway.sessions[0].interrupts == 1
    assert session.point == ("fake", "u-1")


async def test_interrupt_after_step_interrupts_when_the_call_never_answers(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [SlowTool("mcp__jarvis__note", asyncio.Event(), id="t-1")])
    session = await opened(gateway, tools, config, tmp_path)
    task = await streamed(session)
    await asyncio.wait_for(session.interrupt_after_step(0.1), 2)
    await asyncio.wait_for(task, 2)
    assert gateway.sessions[0].interrupts == 1


async def test_interrupt_after_step_waits_for_a_call_the_gate_passed_before_it_is_read(
    gateway, tools, config, tmp_path
):
    release = asyncio.Event()
    outcomes: list[ToolOutcome] = []
    gateway.script(
        "responder",
        [
            Pause(release),
            ToolCall(name="mcp__jarvis__note", input={}, id="t-1"),
            ToolOutcome(tool_use_id="t-1", text="noted", is_error=False),
            Hold(),
        ],
    )
    session = await opened(gateway, tools, config, tmp_path, on_outcome=outcomes.append)
    task = await streamed(session)
    assert await gateway.opens[0]["gate"]("t-1")
    interrupt = asyncio.create_task(session.interrupt_after_step(5.0))
    await asyncio.sleep(0.05)
    assert gateway.sessions[0].interrupts == 0
    release.set()
    await asyncio.wait_for(interrupt, 2)
    await asyncio.wait_for(task, 2)
    assert [(outcome.text, outcome.is_error) for outcome in outcomes] == [("noted", False)]


async def test_a_passed_call_with_no_outcome_holds_nothing_once_the_query_ends(
    gateway, tools, config, tmp_path
):
    release = asyncio.Event()
    gateway.script("responder", [Pause(release), RESULT])
    session = await opened(gateway, tools, config, tmp_path)
    task = await streamed(session)
    assert await gateway.opens[0]["gate"]("t-1")
    release.set()
    await asyncio.wait_for(task, 2)
    await asyncio.wait_for(session.interrupt_after_step(5.0), 1)


async def test_a_speak_call_does_not_hold_interrupt_after_step(gateway, tools, config, tmp_path):
    gateway.script("responder", [*speak("Working on it. "), Hold()])
    session = await opened(gateway, tools, config, tmp_path)
    task = await streamed(session)
    await asyncio.wait_for(session.interrupt_after_step(5.0), 1)
    await asyncio.wait_for(task, 2)
    assert gateway.sessions[0].interrupts == 1


async def test_kept_point_is_the_prompt_echo_while_no_step_completed(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [Hold()])
    session = await opened(gateway, tools, config, tmp_path)
    task = await streamed(session)
    assert session.kept_point(set()) == ("fake", "echo-1")
    await session.interrupt()
    await asyncio.wait_for(task, 2)


async def test_kept_point_is_none_without_a_query(gateway, tools, config, tmp_path):
    gateway.script("responder", [Hold()])
    session = await opened(gateway, tools, config, tmp_path)
    assert session.kept_point(set()) is None


async def test_kept_point_is_the_latest_step_whose_speak_calls_all_played(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [*speak("One. ", call_id="t-s1"), *speak("Two. ", call_id="t-s2"), Hold()],
    )
    session = await opened(gateway, tools, config, tmp_path)
    task = await streamed(session)
    assert session.kept_point({"S1", "S2"}) == ("fake", "auto-1")
    assert session.kept_point({"S1"}) == ("fake", "auto-0")
    assert session.kept_point(set()) == ("fake", "echo-1")
    await session.interrupt()
    await asyncio.wait_for(task, 2)


async def test_kept_point_is_the_latest_step_that_completed_an_action(
    gateway, tools, config, tmp_path
):
    gateway.script(
        "responder",
        [
            *speak("One. ", call_id="t-s1"),
            CallTool("mcp__jarvis__note", id="t-n1", uuid="u-n1"),
            *speak("Two. ", call_id="t-s2"),
            CallTool("mcp__jarvis__note", id="t-n2", uuid="u-n2"),
            *speak("Three. ", call_id="t-s3"),
            Hold(),
        ],
    )
    session = await opened(gateway, tools, config, tmp_path)
    task = await streamed(session)
    assert session.kept_point({"S1", "S2", "S3"}) == ("fake", "auto-4")
    assert session.kept_point({"S1", "S2"}) == ("fake", "u-n2")
    assert session.kept_point(set()) == ("fake", "u-n2")
    assert session.kept_calls(("fake", "u-n1")) == {"t-s1", "t-n1"}
    await session.interrupt()
    await asyncio.wait_for(task, 2)


async def test_an_unplayed_opener_keeps_the_action_that_completed_during_it(
    gateway, tools, config, tmp_path
):
    gateway.script("responder", [CallTool("mcp__jarvis__note", id="t-n1", uuid="u-n1"), Hold()])
    session = await opened(gateway, tools, config, tmp_path)
    task = asyncio.create_task(
        _drain(session.stream("go", TurnContext(text="ctx", injected_ids=[]), opener="On it."))
    )
    await asyncio.sleep(0.05)
    assert session.kept_point(set()) == ("fake", "u-n1")
    assert session.kept_point({"S1"}) == ("fake", "u-n1")
    await session.interrupt()
    await asyncio.wait_for(task, 2)
