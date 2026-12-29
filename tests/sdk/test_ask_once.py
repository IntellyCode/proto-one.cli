import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    CLIConnectionError,
    ResultMessage,
    TextBlock,
)

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.claude_gateway import MUTATING_TOOLS
from jarvis.sdk.client_factory import LONG_WORK_TOOLS
from jarvis.sdk.reading import Reading
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.tools import Access, Act, Tool, Toolset
from jarvis.tools.reply import EMPTY_SCHEMA, text
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner
from tests.rig.permission import PREFIX, denial, served, standing
from tests.sdk.fakes import MemoryUsageStore

TEXT = AssistantMessage(content=[TextBlock(text="An answer.")], model="claude-sonnet-5")
RESULT = ResultMessage(
    subtype="success",
    duration_ms=900,
    duration_api_ms=800,
    is_error=False,
    num_turns=1,
    session_id="s-1",
    stop_reason="end_turn",
    total_cost_usd=0.002,
    result="An answer.",
)
LIMIT = replace(
    RESULT,
    is_error=True,
    api_error_status=429,
    result="You've hit your 5-hour limit · resets 3:15am",
)
CAPPED = replace(RESULT, subtype="error_max_budget_usd", is_error=True, result=None)


class StubClient:
    """`ClaudeSDKClient` stand-in that serves one message list or one error."""

    messages: list = []
    error: BaseException | None = None
    instances: list["StubClient"] = []

    def __init__(self, options):
        self.options = options
        self.queue: asyncio.Queue = asyncio.Queue()
        for message in type(self).messages:
            self.queue.put_nowait(message)
        self.disconnected = False
        type(self).instances.append(self)

    async def connect(self):
        """Connects."""

    async def query(self, prompt: str):
        """Accepts the prompt."""

    async def receive_messages(self):
        """Yields the queued messages, waiting for more once it is empty."""
        if type(self).error is not None:
            raise type(self).error
        while True:
            yield await self.queue.get()

    async def interrupt(self):
        """Does nothing."""

    async def disconnect(self):
        """Marks the client disconnected."""
        self.disconnected = True


@pytest.fixture(autouse=True)
def client(monkeypatch: pytest.MonkeyPatch) -> type[StubClient]:
    import jarvis.sdk.claude_gateway as module

    StubClient.messages = []
    StubClient.error = None
    StubClient.instances = []
    monkeypatch.setattr(module, "ClaudeSDKClient", StubClient)
    return StubClient


@pytest.fixture
def config() -> JarvisConfig:
    return JarvisConfig.load(Path("config/jarvis.yaml"))


@pytest.fixture
def prompt(tmp_path: Path) -> Path:
    path = tmp_path / "prompt.md"
    path.write_text("Answer briefly.")
    return path


def build(config: JarvisConfig, permissions: str = "safe") -> ClaudeGateway:
    return ClaudeGateway(
        config.claude.model_copy(update={"permissions": permissions}),
        FakeRunSink(),
        EventBus(asyncio.get_running_loop()),
        config.usage,
        MemoryUsageStore(),
        owner(),
    )


async def ask(gateway: ClaudeGateway, prompt: Path, cwd: Path):
    return await gateway.ask_once(
        "summary",
        "A question.",
        prompt,
        cwd,
        0.5,
        effort="medium",
        job_id="J-1",
    )


async def test_ask_once_creates_the_folder_and_returns_the_text(config, prompt, tmp_path):
    StubClient.messages = [TEXT, RESULT]
    cwd = tmp_path / "run" / "summary"
    text, result = await ask(build(config), prompt, cwd)
    assert text == "An answer."
    assert result == RunResult(
        session_id="s-1",
        num_turns=1,
        cost_usd=0.002,
        stop_reason="end_turn",
        subtype="success",
        is_error=False,
        result="An answer.",
        context_tokens=None,
    )
    assert cwd.is_dir()
    assert StubClient.instances[0].disconnected


async def test_the_gateway_closes_on_error(config, prompt, tmp_path):
    StubClient.error = CLIConnectionError("connection dropped")
    gateway = build(config)
    with pytest.raises(ConnectionTroubleError):
        await ask(gateway, prompt, tmp_path / "summary")
    assert StubClient.instances[0].disconnected


async def test_usage_paused_closes_the_session_and_the_error_passes_on(config, prompt, tmp_path):
    StubClient.messages = [LIMIT]
    gateway = build(config)
    with pytest.raises(UsagePausedError):
        await ask(gateway, prompt, tmp_path / "summary")
    assert StubClient.instances[0].disconnected
    assert not gateway.available


async def test_the_budget_cap_result_is_returned_and_the_session_closes(config, prompt, tmp_path):
    StubClient.messages = [TEXT, CAPPED]
    text, result = await ask(build(config), prompt, tmp_path / "summary")
    assert text == "An answer."
    assert result.is_error
    assert result.subtype == "error_max_budget_usd"
    assert result.stop_reason == "end_turn"
    assert StubClient.instances[0].disconnected


async def done(args: dict) -> dict:
    return text("done")


def reader_tools() -> Toolset:
    acts = {"recall_thread": Act.LOOK, "mail_mark": Act.CHANGE, "mail_delete": Act.JUDGED}
    return Toolset([Tool(n, n, EMPTY_SCHEMA, act, done) for n, act in acts.items()], 60.0)


@pytest.fixture
def folders(tmp_path: Path) -> Path:
    root = tmp_path.resolve()
    for folder in ("src", "data/logs", "data/memory"):
        (root / folder).mkdir(parents=True)
    return root


def reader_access(root: Path) -> Access:
    data, logs = root / "data", root / "data" / "logs"
    return Access([root / "src", logs], [], [], data, logs, cwd=root / "src")


async def open_reader(
    config, prompt: Path, root: Path, permissions: str = "safe", job_id: str = "J-1"
):
    StubClient.messages = [TEXT, RESULT]
    await build(config, permissions).ask_once(
        "interpretation",
        "A question.",
        prompt,
        root / "src",
        0.5,
        effort="medium",
        job_id=job_id,
        reading=Reading(reader_tools(), reader_access(root), root / "data" / "run"),
    )
    return StubClient.instances[-1].options


@pytest.mark.parametrize("permissions", ["safe", "auto"])
async def test_a_session_with_a_toolset_reads_and_holds_nothing_that_acts(
    config, prompt, folders, permissions
):
    options = await open_reader(config, prompt, folders, permissions)
    assert options.tools == ["Read", "Glob", "Grep"]
    assert served(options) == ["recall_thread"]
    assert options.permission_mode == "dontAsk"
    for name in ("Read", "Glob", "Grep", f"{PREFIX}recall_thread"):
        assert standing(options, name) == "approved"
    acting = [*MUTATING_TOOLS, *LONG_WORK_TOOLS, "WebSearch", "WebFetch", "Skill", "ToolSearch"]
    for name in [*acting, f"{PREFIX}mail_mark", f"{PREFIX}mail_delete"]:
        assert standing(options, name) == "closed", name
    assert options.plugins == []
    assert "no-session-persistence" in options.extra_args


async def test_the_data_folder_is_closed_apart_from_its_open_folder(config, prompt, folders):
    options = await open_reader(config, prompt, folders)
    data = folders / "data"
    assert await denial(options, "Read", {"file_path": str(data / "logs" / "jarvis.log")}) is None
    for closed in (data / "jarvis.db", data / "memory" / "MEMORY.md"):
        assert await denial(options, "Read", {"file_path": str(closed)})
    denied = json.loads(Path(options.settings).read_text())["permissions"]["deny"]
    assert f"Read(/{data / 'memory'}/**)" in denied
    assert not any("/data/logs" in rule for rule in denied)


async def test_each_job_writes_its_own_settings_file(config, prompt, folders):
    first = await open_reader(config, prompt, folders, job_id="J-1")
    second = await open_reader(config, prompt, folders, job_id="J-2")
    assert first.settings != second.settings


async def test_a_question_past_its_time_ends_and_closes_the_session(config, prompt, tmp_path):
    with pytest.raises(TimeoutError, match="no answer within 0.01 s"):
        await build(config).ask_once(
            "summary",
            "A question.",
            prompt,
            tmp_path / "once",
            0.5,
            effort="low",
            job_id="J-1",
            timeout_s=0.01,
        )
    assert StubClient.instances[0].disconnected
