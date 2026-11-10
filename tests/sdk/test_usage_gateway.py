import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from claude_agent_sdk import ResultMessage

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.usage_paused_error import UsagePausedError
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner
from tests.sdk.fakes import MemoryUsageStore

RESULT = ResultMessage(
    subtype="success",
    duration_ms=900,
    duration_api_ms=800,
    is_error=False,
    num_turns=1,
    session_id="s-1",
    stop_reason="end_turn",
    total_cost_usd=0.001,
    result="ready",
)
LIMIT = replace(
    RESULT,
    is_error=True,
    api_error_status=429,
    result="You've hit your 5-hour limit · resets 3:15am",
)


class StubClient:
    """`ClaudeSDKClient` stand-in that serves one message list."""

    messages: list[ResultMessage] = []

    def __init__(self, options):
        self.options = options
        self.queue: asyncio.Queue = asyncio.Queue()
        for message in type(self).messages:
            self.queue.put_nowait(message)

    async def connect(self):
        """Connects."""

    async def query(self, prompt: str):
        """Accepts the prompt."""

    async def receive_messages(self):
        """Yields the queued messages, waiting for more once it is empty."""
        while True:
            yield await self.queue.get()

    async def interrupt(self):
        """Does nothing."""

    async def disconnect(self):
        """Disconnects."""


@pytest.fixture(autouse=True)
def client(monkeypatch: pytest.MonkeyPatch) -> type[StubClient]:
    import jarvis.sdk.claude_gateway as module

    StubClient.messages = []
    monkeypatch.setattr(module, "ClaudeSDKClient", StubClient)
    return StubClient


@pytest.fixture
def config() -> JarvisConfig:
    return JarvisConfig.load(Path("config/jarvis.yaml"))


def build(config: JarvisConfig, tmp_path: Path) -> ClaudeGateway:
    return ClaudeGateway(
        config.claude,
        config.budget,
        FakeRunSink(),
        EventBus(asyncio.get_running_loop()),
        config.usage,
        MemoryUsageStore(),
        owner(),
        tmp_path / "probe.md",
        tmp_path / "probe",
    )


async def test_a_pause_refuses_open_and_the_budget_check(config, tmp_path):
    gateway = build(config, tmp_path)
    await gateway.usage.observe_limit(LIMIT.result)
    assert not gateway.available
    assert not await gateway.allows("responder")
    with pytest.raises(UsagePausedError, match="start again after 3:15am"):
        await gateway.open(
            "responder",
            "medium",
            "J-1",
            system_prompt=tmp_path / "prompt.md",
            cwd=tmp_path,
            max_turns=1,
        )
    session = await gateway.open(
        "responder",
        "medium",
        "J-1",
        bypass=True,
        system_prompt=tmp_path / "prompt.md",
        cwd=tmp_path,
        max_turns=1,
    )
    assert isinstance(session, SdkSession)


async def test_allows_every_named_role_until_usage_is_spent(config, tmp_path):
    gateway = build(config, tmp_path)
    assert await gateway.allows("sleep_agent", "verifier")
    await gateway.usage.observe_limit(LIMIT.result)
    assert not await gateway.allows("sleep_agent", "verifier")


async def test_a_successful_probe_clears_the_pause(config, tmp_path, client):
    client.messages = [RESULT]
    gateway = build(config, tmp_path)
    await gateway.usage.observe_limit(LIMIT.result)
    assert await gateway.probe()
    assert gateway.available


async def test_a_probe_that_meets_the_limit_reports_failure(config, tmp_path, client):
    client.messages = [LIMIT]
    gateway = build(config, tmp_path)
    await gateway.usage.observe_limit(LIMIT.result)
    assert not await gateway.probe()
    assert not gateway.available
