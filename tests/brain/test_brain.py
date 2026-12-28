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


@pytest.mark.parametrize("existing", [None, "", "- kept\n"])
async def test_a_start_with_the_memory_file_on_creates_it_or_leaves_it_as_it_is(
    config: JarvisConfig, gateway, memory, bus, policy, existing
):
    gateway.script("responder")
    memory_config = config.memory_file.model_copy(update={"enabled": True})
    brain = Brain(
        config.model_copy(update={"memory_file": memory_config}),
        gateway,
        memory,
        bus,
        owner(),
        lambda: 0.0,
        policy=policy,
        tool_summary="",
        held=no_held,
    )
    path = config.paths.data_dir / "memory" / "MEMORY.md"
    if existing is not None:
        path.parent.mkdir(parents=True)
        path.write_text(existing)
    await brain.start()
    await brain.close(False)
    if existing is None:
        assert (
            path.read_text() == "## Facts\n\n## Standing preferences\n\n## Recent\n\n## Mistakes\n"
        )
    else:
        assert path.read_text() == existing
    assert [options["role"] for options in gateway.opens] == ["responder"]
