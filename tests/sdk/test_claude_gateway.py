import asyncio
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from tests.fakes import FakeRunSink


class StubClient:
    """`ClaudeSDKClient` stand-in that holds the options and connects."""

    def __init__(self, options):
        self.options = options

    async def connect(self):
        """Connects."""

    async def receive_messages(self):
        """Yields the messages of the stream."""
        if False:
            yield


@pytest.fixture(autouse=True)
def client(monkeypatch: pytest.MonkeyPatch):
    import jarvis.sdk.claude_gateway as module

    monkeypatch.setattr(module, "ClaudeSDKClient", StubClient)


@pytest.fixture
def config() -> JarvisConfig:
    return JarvisConfig.load(Path("config/jarvis.yaml"))


async def test_the_mind_and_the_reflective_self_log_tool_results(config, tmp_path):
    gateway = ClaudeGateway(
        config.claude,
        config.budget,
        FakeRunSink(),
        EventBus(asyncio.get_running_loop()),
        tool_log_chars=100,
    )
    options = {"system_prompt": tmp_path / "prompt.md", "cwd": tmp_path}
    mind = await gateway.open("responder", "medium", "J-1", **options)
    reflect = await gateway.open("reflect", "medium", "J-1", **options)
    worker = await gateway.open("worker", "medium", "J-1", **options)
    assert mind._log_chars == 100
    assert reflect._log_chars == 100
    assert worker._log_chars is None
