import asyncio
import json
from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server
from loguru import logger

from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.workers.session_lost_error import SessionLostError
from jarvis.workers.worker_options import WorkerOptions
from jarvis.workers.worker_session import WorkerSession
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail, RunTool
from tests.workers.samples import ANSWER, answer_reply, echoed, reply

OPTIONS = WorkerOptions(
    effort="low",
    job_id="K-1",
    system_prompt=Path("/notes/system.md"),
    cwd=Path("/notes"),
    tools=["Read", "Glob", "Grep"],
    read_roots=[Path("/notes")],
    write_roots=[],
    writes=False,
    trusted=False,
    settings=Path("/notes/settings.json"),
    deny=[],
    max_budget_usd=1.0,
    worker_mcp=create_sdk_mcp_server("jarvis"),
    mcp_tools=["think"],
)


def noop(kind: str, text: str, is_error: bool) -> None:
    """Does nothing with the stream entry."""


async def run_tool(data: dict) -> None:
    """Does nothing for the tool call."""


class ResumeFails(FakeClaudeGateway):
    """A gateway whose resume raises the CLI's missing-session error."""

    async def open(self, role, effort, job_id, **option_kwargs):
        """Raises the missing-session error on resume."""
        if "resume" in option_kwargs:
            raise RuntimeError("No conversation found with session ID: s-1")
        return await super().open(role, effort, job_id, **option_kwargs)


class OpenFails(FakeClaudeGateway):
    """A gateway whose every open raises the CLI's missing-session error."""

    async def open(self, role, effort, job_id, **option_kwargs):
        """Raises the missing-session error."""
        raise RuntimeError("No conversation found with session ID: s-1")


async def test_the_first_open_asks_for_the_session_id_and_persists():
    gateway = FakeClaudeGateway()
    gateway.script("worker", answer_reply())
    session = WorkerSession(gateway, OPTIONS, "s-9", noop)
    await session.open()
    [opened] = gateway.opens
    assert opened["session_id"] == "s-9"
    assert opened["persist"] is True
    assert "resume" not in opened


async def test_every_reopen_resumes_with_persistence_on():
    gateway = FakeClaudeGateway()
    gateway.script("worker", answer_reply())
    gateway.script("worker", answer_reply())
    gateway.script("worker", answer_reply())
    session = WorkerSession(gateway, OPTIONS, "s-9", noop)
    await session.open()
    await session.close()
    await session.open()
    await session.close()
    await session.open()
    assert [opened["persist"] for opened in gateway.opens] == [True, True, True]
    assert gateway.opens[0]["session_id"] == "s-9"
    assert "resume" not in gateway.opens[0]
    for opened in gateway.opens[1:]:
        assert opened["resume"] == "s-9"
        assert "session_id" not in opened


async def test_each_tool_call_becomes_a_step():
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        [
            PromptEcho(text="Read the note."),
            RunTool("Read", run_tool, {"file_path": "/notes/a.md"}),
            *answer_reply(),
        ],
    )
    entries: list[tuple[str, str, bool]] = []
    session = WorkerSession(
        gateway,
        OPTIONS,
        "s-1",
        lambda kind, text, is_error: entries.append((kind, text, is_error)),
    )
    await session.run("Read the note.", [])
    assert [text for kind, text, _ in entries if kind == "call"] == ["Read /notes/a.md"]


async def test_the_stream_reports_prompts_text_calls_and_results():
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        [
            PromptEcho(text="brief"),
            ToolCall(name="Read", input={"file_path": "/n/a.md"}, id="t1"),
            ToolOutcome(tool_use_id="t1", text="1\tline", is_error=False),
            *answer_reply(),
        ],
    )
    entries: list[tuple[str, str, bool]] = []
    session = WorkerSession(
        gateway,
        OPTIONS,
        "s-1",
        lambda kind, text, is_error: entries.append((kind, text, is_error)),
    )
    async with asyncio.timeout(1.0):
        text, _, _ = await session.run("brief", [])
    answer = json.dumps(ANSWER)
    assert entries == [
        ("prompt", "brief", False),
        ("call", "Read /n/a.md", False),
        ("result", "Read: 1\tline", False),
        ("text", answer, False),
    ]
    assert text == answer


async def test_a_failed_tool_result_is_marked_an_error():
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        [
            PromptEcho(text="brief"),
            ToolCall(name="Bash", input={"command": "false"}, id="t2"),
            ToolOutcome(tool_use_id="t2", text="boom", is_error=True),
            *answer_reply(),
        ],
    )
    entries: list[tuple[str, str, bool]] = []
    session = WorkerSession(
        gateway,
        OPTIONS,
        "s-1",
        lambda kind, text, is_error: entries.append((kind, text, is_error)),
    )
    await session.run("brief", [])
    assert ("result", "Bash: boom", True) in entries


async def test_a_result_without_its_call_names_the_tool_generically():
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        [
            PromptEcho(text="brief"),
            ToolOutcome(tool_use_id="missing", text="loose", is_error=False),
            *answer_reply(),
        ],
    )
    entries: list[tuple[str, str, bool]] = []
    session = WorkerSession(
        gateway,
        OPTIONS,
        "s-1",
        lambda kind, text, is_error: entries.append((kind, text, is_error)),
    )
    await session.run("brief", [])
    assert ("result", "tool: loose", False) in entries


async def test_every_message_stamps_last_activity():
    ticks = iter(range(10))

    def clock() -> float:
        return float(next(ticks))

    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        [
            PromptEcho(text="Read the note."),
            RunTool("Read", run_tool, {"file_path": "/notes/a.md"}),
            TextDelta(text="."),
            *answer_reply(),
        ],
    )
    session = WorkerSession(gateway, OPTIONS, "s-1", noop, clock=clock)
    await session.run("Read the note.", [])
    assert session.last_activity == 5.0


async def test_a_message_waiting_before_the_round_is_live_goes_after_the_prompt():
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        echoed("Go.", reply("one", cost=0.1)),
        echoed("[Jarvis] First.", reply("two", cost=0.2)),
    )
    session = WorkerSession(gateway, OPTIONS, "s-1", noop)
    async with asyncio.timeout(1.0):
        text, result, results = await session.run("Go.", ["First."])
    [opened] = gateway.sessions
    assert opened.prompts == ["Go.", "[Jarvis] First."]
    assert text == "two"
    assert [r.cost_usd for r in results] == [0.1, 0.2]
    assert result is results[-1]


async def test_flush_outside_a_round_keeps_the_inbox():
    gateway = FakeClaudeGateway()
    session = WorkerSession(gateway, OPTIONS, "s-9", noop)
    inbox = ["First."]
    session._inbox = inbox
    await session.flush()
    assert inbox == ["First."]
    assert gateway.opens == []


async def test_a_second_run_during_a_round_raises():
    reached = asyncio.Event()
    go = asyncio.Event()

    async def gate(_data: dict) -> None:
        reached.set()
        await asyncio.wait_for(go.wait(), 1.0)

    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        [
            RunTool("Read", gate, {"file_path": "/notes/a.md"}),
            PromptEcho(text="first"),
            *reply("the answer"),
        ],
    )
    session = WorkerSession(gateway, OPTIONS, "s-1", noop)
    round_ = asyncio.create_task(session.run("first", []))
    await asyncio.wait_for(reached.wait(), 1.0)
    with pytest.raises(RuntimeError, match="A round is running"):
        await session.run("second", [])
    go.set()
    async with asyncio.timeout(1.0):
        await round_


async def test_a_result_after_the_round_ended_is_logged_and_dropped():
    warnings: list[str] = []
    sink = logger.add(lambda line: warnings.append(str(line)), level="WARNING", format="{message}")
    late = RunResult(
        session_id="s-1",
        num_turns=1,
        cost_usd=0.1,
        stop_reason="end_turn",
        is_error=False,
        result="late",
    )
    try:
        gateway = FakeClaudeGateway()
        gateway.script("worker", [PromptEcho(text="first"), *reply("the answer"), late])
        session = WorkerSession(gateway, OPTIONS, "s-1", noop)
        text, _, results = await session.run("first", [])
        assert (text, len(results)) == ("the answer", 1)
        async with asyncio.timeout(1.0):
            while not warnings:
                await asyncio.sleep(0)
        assert any("Task s-1 streamed RunResult after its round ended" in line for line in warnings)
    finally:
        logger.remove(sink)


async def test_a_reader_error_is_logged_with_its_traceback():
    records: list[str] = []
    sink = logger.add(lambda line: records.append(str(line)), level="ERROR", format="{message}")
    try:
        gateway = FakeClaudeGateway()
        gateway.script(
            "worker", [PromptEcho(text="first"), Fail(RuntimeError("connection dropped"))]
        )
        session = WorkerSession(gateway, OPTIONS, "s-1", noop)
        async with asyncio.timeout(1.0):
            with pytest.raises(RuntimeError, match="connection dropped"):
                await session.run("first", [])
        assert any("Task session s-1 failed" in line for line in records)
    finally:
        logger.remove(sink)


async def test_the_cut_clears_at_each_round():
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        [PromptEcho(text="first"), *reply("one")],
        [PromptEcho(text="second"), *reply("two")],
    )
    session = WorkerSession(gateway, OPTIONS, "s-1", noop)
    await session.run("first", [])
    assert session.cut is False
    await session.interrupt()
    assert session.cut is True
    async with asyncio.timeout(1.0):
        text, _, _ = await session.run("second", [])
    assert (text, session.cut) == ("two", False)


async def test_a_failed_resume_raises_session_lost_with_its_cause():
    session = WorkerSession(ResumeFails(), OPTIONS, "s-1", noop)
    session.started = True
    with pytest.raises(SessionLostError) as caught:
        await session.run("x", [])
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert str(caught.value.__cause__) == "No conversation found with session ID: s-1"
    assert session.busy is False


async def test_a_failed_first_open_raises_its_own_error():
    session = WorkerSession(OpenFails(), OPTIONS, "s-1", noop)
    with pytest.raises(RuntimeError, match="No conversation found"):
        await session.run("x", [])
    assert session.busy is False


async def test_a_usage_pause_at_resume_stays_a_usage_pause():
    gateway = FakeClaudeGateway()
    gateway.available = False
    session = WorkerSession(gateway, OPTIONS, "s-1", noop)
    session.started = True
    with pytest.raises(UsagePausedError):
        await session.run("x", [])

