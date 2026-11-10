import asyncio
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
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.sdk.wiki_confinement_hook import WikiConfinementHook
from tests.fakes import FakeClaudeGateway, FakeRunSink
from tests.fakes.fake_sdk_session import Fail, Hold
from tests.fakes.owner import owner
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
CONVERTED_ROLES = [
    "personality",
    "escalation",
    "sleep_agent",
    "sleep_light",
    "verifier",
    "lessons",
]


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


def build(config: JarvisConfig) -> ClaudeGateway:
    return ClaudeGateway(
        config.claude,
        config.budget,
        FakeRunSink(),
        EventBus(asyncio.get_running_loop()),
        config.usage,
        MemoryUsageStore(),
        owner(),
    )


async def ask(gateway: ClaudeGateway, prompt: Path, cwd: Path, **options):
    return await gateway.ask_once(
        "personality",
        "A question.",
        prompt,
        cwd,
        0.5,
        effort="medium",
        job_id="J-1",
        **options,
    )


async def test_ask_once_creates_the_folder_and_returns_the_text(config, prompt, tmp_path):
    StubClient.messages = [TEXT, RESULT]
    cwd = tmp_path / "run" / "personality"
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
        await ask(gateway, prompt, tmp_path / "personality")
    assert StubClient.instances[0].disconnected


async def test_the_gateway_closes_on_cancellation(config, prompt, tmp_path):
    gateway = build(config)
    task = asyncio.create_task(ask(gateway, prompt, tmp_path / "personality"))
    while not StubClient.instances:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert StubClient.instances[0].disconnected


async def test_usage_paused_closes_the_session_and_the_error_passes_on(
    config, prompt, tmp_path
):
    StubClient.messages = [LIMIT]
    gateway = build(config)
    with pytest.raises(UsagePausedError):
        await ask(gateway, prompt, tmp_path / "personality")
    assert StubClient.instances[0].disconnected
    assert not gateway.available


async def test_the_budget_cap_result_is_returned_and_the_session_closes(
    config, prompt, tmp_path
):
    StubClient.messages = [TEXT, CAPPED]
    text, result = await ask(build(config), prompt, tmp_path / "personality")
    assert text == "An answer."
    assert result.is_error
    assert result.subtype == "error_max_budget_usd"
    assert result.stop_reason == "end_turn"
    assert StubClient.instances[0].disconnected


async def test_extra_options_pass_through_untouched(config, prompt, tmp_path):
    StubClient.messages = [RESULT]
    wiki = tmp_path / "wiki"
    await ask(
        build(config),
        prompt,
        tmp_path / "personality",
        thinking="disabled",
        tools=["Read"],
        confine=[wiki],
    )
    options = StubClient.instances[0].options
    assert options.thinking == {"type": "disabled"}
    assert options.allowed_tools == ["Read"]
    assert options.max_turns == 1
    assert options.max_budget_usd == 0.5
    [matcher] = options.hooks["PreToolUse"]
    assert isinstance(matcher.hooks[0], WikiConfinementHook)
    assert matcher.matcher == "Read|Glob|Grep"


@pytest.mark.parametrize("role", CONVERTED_ROLES)
async def test_every_converted_role_keeps_the_sdk_session_invariants(
    role, config, prompt, tmp_path
):
    StubClient.messages = [RESULT]
    gateway = build(config)
    await gateway.ask_once(
        role,
        "A question.",
        prompt,
        tmp_path / "run",
        0.5,
        effort="low",
        job_id="J-1",
    )
    options = StubClient.instances[0].options
    assert options.model == config.claude.roles[role]
    assert options.strict_mcp_config is True
    assert options.setting_sources == []
    assert options.extra_args == {"no-session-persistence": None}
    assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert Path(options.system_prompt["path"]).is_absolute()
    assert Path(options.cwd).is_absolute()


def scripted(gateway: FakeClaudeGateway, *messages) -> None:
    gateway.script("personality", list(messages))


def run_result(**update) -> RunResult:
    fields = {
        "session_id": "s-1",
        "num_turns": 1,
        "cost_usd": 0.1,
        "stop_reason": "end_turn",
        "is_error": False,
        "result": "An answer.",
    }
    return RunResult(**{**fields, **update})


async def ask_fake(gateway: FakeClaudeGateway, prompt: Path, cwd: Path, **options):
    return await gateway.ask_once(
        "personality", "A question.", prompt, cwd, 0.5,
        effort="medium", job_id="J-1", **options,
    )


async def test_the_fake_gateway_closes_after_success(tmp_path):
    gateway = FakeClaudeGateway()
    scripted(gateway, AssistantText(text="An answer."), run_result())
    text, result = await ask_fake(gateway, tmp_path / "prompt.md", tmp_path / "run")
    assert text == "An answer."
    assert result.is_error is False
    assert gateway.sessions[0].closed
    assert (tmp_path / "run").is_dir()


async def test_the_fake_gateway_closes_on_error(tmp_path):
    gateway = FakeClaudeGateway()
    scripted(gateway, Fail(RuntimeError("boom")))
    with pytest.raises(RuntimeError, match="boom"):
        await ask_fake(gateway, tmp_path / "prompt.md", tmp_path / "run")
    assert gateway.sessions[0].closed


async def test_the_fake_gateway_closes_on_cancellation(tmp_path):
    gateway = FakeClaudeGateway()
    scripted(gateway, Hold())
    task = asyncio.create_task(
        ask_fake(gateway, tmp_path / "prompt.md", tmp_path / "run")
    )
    while not gateway.sessions:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gateway.sessions[0].closed


async def test_the_fake_gateway_closes_on_usage_paused_and_the_error_passes_on(tmp_path):
    gateway = FakeClaudeGateway()
    scripted(gateway, Fail(UsagePausedError("Usage is spent.")))
    with pytest.raises(UsagePausedError, match="Usage is spent."):
        await ask_fake(gateway, tmp_path / "prompt.md", tmp_path / "run")
    assert gateway.sessions[0].closed


async def test_the_fake_gateway_returns_a_budget_capped_result_and_closes(tmp_path):
    gateway = FakeClaudeGateway()
    scripted(gateway, run_result(is_error=True, stop_reason=None, result=None))
    text, result = await ask_fake(gateway, tmp_path / "prompt.md", tmp_path / "run")
    assert text == ""
    assert result.is_error
    assert gateway.sessions[0].closed


async def test_the_fake_gateway_records_the_options_it_is_given(tmp_path):
    gateway = FakeClaudeGateway()
    scripted(gateway, run_result())
    await ask_fake(
        gateway,
        tmp_path / "prompt.md",
        tmp_path / "run",
        thinking="disabled",
        tools=["Read"],
        confine=[tmp_path / "wiki"],
    )
    [opened] = gateway.opens
    assert opened == {
        "role": "personality",
        "effort": "medium",
        "job_id": "J-1",
        "system_prompt": tmp_path / "prompt.md",
        "cwd": tmp_path / "run",
        "max_turns": 1,
        "max_budget_usd": 0.5,
        "thinking": "disabled",
        "tools": ["Read"],
        "confine": [tmp_path / "wiki"],
    }
