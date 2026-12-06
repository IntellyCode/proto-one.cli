import pytest
from claude_agent_sdk import tool

from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import HandoverState
from jarvis.memory import MemoryStore
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.brain.conftest import no_held
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner


@pytest.fixture
def policy(config: JarvisConfig, tmp_path) -> WorkerPolicy:
    paths = config.paths.model_copy(
        update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
    )
    return WorkerPolicy(AccessConfig(deny_read=[]), paths, tmp_path)


async def test_close_closes_the_responder_session(
    config: JarvisConfig,
    gateway: FakeClaudeGateway,
    memory: MemoryStore,
    bus: EventBus,
    policy: WorkerPolicy,
):
    gateway.script("responder")
    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
    )
    assert await brain.start() == "ready"
    await brain.close(False)
    assert gateway.sessions[0].closed
    assert [options["role"] for options in gateway.opens] == ["responder"]


async def test_the_brain_serves_its_extra_tools(config, gateway, memory, bus, policy):
    @tool("reload", "Reloads.", EMPTY_SCHEMA)
    async def reload(args):
        return text("Reloading.")

    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
        extra=[reload],
    )
    assert brain.tools.names == ["speak", "reload"]


async def test_the_snapshot_is_the_responders_history(config, gateway, memory, bus, policy):
    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
    )
    state = HandoverState(summary="Earlier.", lines=["[Person: Alex]: Hi."], pending=[])
    brain.restore(state, "C-1")
    assert brain.snapshot() == state
    assert brain.responder.origin == ("C-1", None)


class PassLog:
    """Records the memory pass calls of a brain."""

    def __init__(self, brain: Brain):
        self.calls: list[str] = []
        brain.reflector.start = lambda: self.calls.append("start")
        brain.reflector.close = self.close

    async def close(self):
        """Records the shutdown pass."""
        self.calls.append("close")


async def test_a_normal_start_runs_the_catch_up_in_the_background_and_a_close_runs_the_pass(
    config, gateway, memory, bus, policy
):
    gateway.script("responder")
    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
    )
    log = PassLog(brain)
    await brain.start()
    await brain.close(False)
    assert log.calls == ["start", "close"]


async def test_a_reload_runs_no_catch_up_and_no_pass_and_keeps_the_transcript(
    config, gateway, memory, bus, policy
):
    gateway.script("responder")
    brain = Brain(
        config,
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
    )
    log = PassLog(brain)
    brain.restore(HandoverState(summary=None, lines=[], pending=[]), "C-1")
    await brain.start()
    await brain.close(True)
    assert log.calls == []
