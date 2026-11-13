import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from loguru import logger

from jarvis.app import step_in
from jarvis.app.step_in import StepInRunner
from jarvis.config import JarvisConfig
from jarvis.sdk.client_factory import ClientFactory
from jarvis.workers.step_in import StepIn


def step(**changes: Any) -> StepIn:
    """Returns a released session with the test defaults and `changes` applied."""
    values = {
        "task_id": "K-1",
        "session_id": "S-1",
        "cwd": Path("/tmp/folder"),
        "settings": Path("/tmp/settings.json"),
        "core": "worker",
        "tools": ["Read", "Grep"],
        "allowed": ["Read"],
        "add_dirs": [Path("/tmp/writes")],
        "trusted": True,
        "mode": "auto",
    }
    values.update(changes)
    return StepIn(**values)


class FakeSession:
    """A worker session that reports whether it is busy."""

    def __init__(self, busy: bool) -> None:
        self.busy = busy


class FakePool:
    """The pool's step-in surface over one released session."""

    def __init__(
        self,
        session: StepIn,
        busy: bool = False,
        error: Exception | None = None,
        gate: asyncio.Event | None = None,
    ) -> None:
        self._step = session
        self._busy = busy
        self._error = error
        self._gate = gate
        self.released = 0
        self.reclaimed: list[str] = []
        self._record = SimpleNamespace(task_id=session.task_id, core=session.core)

    def session(self, task_id: str) -> FakeSession:
        """Returns the fake session for `task_id`."""
        return FakeSession(self._busy)

    def all(self) -> list[SimpleNamespace]:
        """Returns the record of the task."""
        return [self._record]

    async def release_session(self, task_id: str) -> StepIn:
        """Returns the released session after the gate opens, or raises the test's error."""
        self.released += 1
        if self._gate is not None:
            await self._gate.wait()
        if self._error is not None:
            raise self._error
        return self._step

    async def reclaim_session(self, task_id: str) -> None:
        """Records the reclaim of `task_id`."""
        self.reclaimed.append(task_id)


class FakeUI:
    """A terminal UI that records system lines and suspends on request."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.work = 0

    def show_system(self, text: str) -> None:
        """Records one system line."""
        self.lines.append(text)

    def show_work(self) -> None:
        """Counts one return to the work page."""
        self.work += 1

    @asynccontextmanager
    async def suspended(self) -> AsyncIterator[int]:
        """Yields the fake terminal descriptor."""
        yield 9


class FakeProcess:
    """A child process that exits when its block is set."""

    def __init__(self, block: asyncio.Event | None = None) -> None:
        self.terminated = False
        self._block = block

    async def wait(self) -> int:
        """Waits for the block and returns the exit code."""
        if self._block is not None and not self.terminated:
            await self._block.wait()
        return 0

    def terminate(self) -> None:
        """Ends the child and releases its wait."""
        self.terminated = True
        if self._block is not None:
            self._block.set()


def fake_exec(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[tuple],
    error: Exception | None = None,
    process: FakeProcess | None = None,
):
    """Replaces `create_subprocess_exec` with a fake that records its arguments."""

    async def exec_(*args: str, **kwargs: Any) -> FakeProcess:
        calls.append((args, kwargs))
        if error is not None:
            raise error
        return process if process is not None else FakeProcess()

    monkeypatch.setattr(step_in.asyncio, "create_subprocess_exec", exec_)


async def test_a_busy_worker_shows_that_it_opens_after_its_step(
    monkeypatch: pytest.MonkeyPatch,
):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    ui = FakeUI()
    await StepInRunner(FakePool(step(), busy=True), ui, None).open("K-1")
    assert ui.lines == ["worker opens when its current step ends"]


async def test_the_command_carries_resume_settings_tools_and_mode(
    monkeypatch: pytest.MonkeyPatch,
):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    await StepInRunner(FakePool(step()), FakeUI(), None).open("K-1")
    args, kwargs = calls[0]
    assert args == (
        "claude",
        "--resume=S-1",
        "--permission-mode",
        "auto",
        "--settings",
        "/tmp/settings.json",
        "--tools",
        "Read,Grep,Write,Edit,Bash,NotebookEdit",
        "--allowedTools",
        "Read",
        "--strict-mcp-config",
        "--add-dir",
        "/tmp/writes",
        "--setting-sources",
        "project",
    )
    assert kwargs["cwd"] == Path("/tmp/folder")
    assert (kwargs["stdin"], kwargs["stdout"], kwargs["stderr"]) == (0, 1, 9)


async def test_the_config_dir_reaches_the_child_environment(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    runner = StepInRunner(FakePool(step(trusted=False)), FakeUI(), Path("/tmp/config"))
    await runner.open("K-1")
    args, kwargs = calls[0]
    env = kwargs["env"]
    assert env["CLAUDE_CONFIG_DIR"] == "/tmp/config"
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert args[-2:] == ("--setting-sources", "")


async def test_the_session_is_reclaimed_after_exit(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    pool = FakePool(step())
    await StepInRunner(pool, FakeUI(), None).open("K-1")
    assert pool.reclaimed == ["K-1"]


async def test_the_session_is_reclaimed_when_the_child_fails(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls, error=RuntimeError("claude is missing"))
    pool = FakePool(step())
    with pytest.raises(RuntimeError):
        await StepInRunner(pool, FakeUI(), None).open("K-1")
    assert pool.reclaimed == ["K-1"]


async def test_a_task_without_session_says_so(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    pool = FakePool(step(), error=KeyError("K-1"))
    ui = FakeUI()
    await StepInRunner(pool, ui, None).open("K-1")
    assert ui.lines == ["K-1 has no session to open"]
    assert pool.reclaimed == []
    assert calls == []


async def test_start_returns_while_the_release_waits(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    gate = asyncio.Event()
    pool = FakePool(step(), busy=True, gate=gate)
    ui = FakeUI()
    runner = StepInRunner(pool, ui, None)
    runner.start("K-1")
    await asyncio.sleep(0)
    assert runner.active
    assert ui.lines == ["worker opens when its current step ends"]
    assert pool.reclaimed == []
    gate.set()
    await asyncio.wait_for(runner._task, 1)
    assert not runner.active
    assert pool.reclaimed == ["K-1"]


async def test_a_second_start_shows_one_line_and_waits_for_the_first(
    monkeypatch: pytest.MonkeyPatch,
):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    gate = asyncio.Event()
    pool = FakePool(step(), busy=True, gate=gate)
    ui = FakeUI()
    runner = StepInRunner(pool, ui, None)
    runner.start("K-1")
    await asyncio.sleep(0)
    runner.start("K-1")
    assert pool.released == 1
    assert ui.lines[-1] == "One worker session opens at a time; worker holds it"
    gate.set()
    await asyncio.wait_for(runner._task, 1)


async def test_close_ends_the_child_and_reclaims(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    block = asyncio.Event()
    process = FakeProcess(block)
    fake_exec(monkeypatch, calls, process=process)
    pool = FakePool(step())
    runner = StepInRunner(pool, FakeUI(), None)
    runner.start("K-1")
    for _ in range(20):
        await asyncio.sleep(0)
    assert len(calls) == 1
    await asyncio.wait_for(runner.close(), 1)
    assert process.terminated
    assert pool.reclaimed == ["K-1"]
    assert not runner.active


async def test_a_failing_step_in_is_logged(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls, error=RuntimeError("claude is missing"))
    pool = FakePool(step())
    runner = StepInRunner(pool, FakeUI(), None)
    records: list[str] = []
    handler_id = logger.add(lambda message: records.append(str(message)), level="ERROR")
    try:
        runner.start("K-1")
        await asyncio.gather(runner._task, return_exceptions=True)
    finally:
        logger.remove(handler_id)
    assert any("Step-in of K-1 failed" in record for record in records)
    assert pool.reclaimed == ["K-1"]


async def test_the_work_page_returns_after_exit(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    pool = FakePool(step())
    ui = FakeUI()
    await StepInRunner(pool, ui, None).open("K-1")
    assert ui.work == 1
    assert pool.reclaimed == ["K-1"]
    fake_exec(monkeypatch, calls, error=RuntimeError("claude is missing"))
    pool = FakePool(step())
    ui = FakeUI()
    with pytest.raises(RuntimeError):
        await StepInRunner(pool, ui, None).open("K-1")
    assert ui.work == 1


async def test_a_read_only_worker_opens_with_its_read_tools(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    await StepInRunner(FakePool(step(add_dirs=[])), FakeUI(), None).open("K-1")
    args, _ = calls[0]
    assert args[args.index("--tools") + 1] == "Read,Grep"
    assert "--add-dir" not in args


async def test_a_safe_worker_opens_with_its_read_tools_and_without_project_settings(
    monkeypatch: pytest.MonkeyPatch,
):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    runner = StepInRunner(FakePool(step(mode="dontAsk", trusted=True)), FakeUI(), None)
    await runner.open("K-1")
    args, kwargs = calls[0]
    assert args[args.index("--tools") + 1] == "Read,Grep"
    assert args[-2:] == ("--setting-sources", "")
    assert kwargs["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


@pytest.mark.parametrize(
    ("permissions", "writes", "trusted"),
    [("auto", True, True), ("auto", False, True), ("safe", True, True), ("auto", True, False)],
)
async def test_the_cli_matches_the_sdk_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    permissions: str,
    writes: bool,
    trusted: bool,
):
    calls: list[tuple] = []
    fake_exec(monkeypatch, calls)
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    claude = config.claude.model_copy(update={"permissions": permissions})
    tools = ["Read", "Glob", "Grep", "WebSearch", "WebFetch"]
    roots = [tmp_path / "writes"] if writes else []
    options = ClientFactory(claude).options(
        "worker",
        "medium",
        system_prompt=config.paths.config_dir / "prompts" / "worker.md",
        cwd=tmp_path,
        tools=tools,
        write_roots=roots,
        writes=writes,
        trusted=trusted,
    )
    released = step(
        tools=tools,
        add_dirs=roots,
        trusted=trusted,
        mode="auto" if permissions == "auto" else "dontAsk",
    )
    await StepInRunner(FakePool(released), FakeUI(), None).open("K-1")
    args, _ = calls[0]
    assert args[args.index("--tools") + 1].split(",") == options.tools
    assert args[args.index("--setting-sources") + 1] == ",".join(options.setting_sources)
