import pytest

from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import HandoverState
from jarvis.reflection.reflection_session import ReflectionSession
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail

RESULT = RunResult(
    session_id="s-1",
    num_turns=1,
    cost_usd=0.01,
    stop_reason="end_turn",
    is_error=False,
    result="",
    context_tokens=1000,
)


class StubTools:
    """`ReflectionTools` stand-in with one tool name."""

    names = ["pass_thought"]

    def server(self):
        """Returns a placeholder server."""
        return "server"


class StubPrompt:
    """`ReflectionPrompt` stand-in recording each write."""

    def __init__(self, tmp_path):
        self._tmp_path = tmp_path
        self.calls: list[tuple[str, str | None, list[str]]] = []

    async def write(self, job_id, summary, carried):
        """Records the call and returns a path."""
        self.calls.append((job_id, summary, carried))
        return self._tmp_path / f"{job_id}.md"


async def summarise(summary, lines, job_id):
    return "summary"


@pytest.fixture
def gateway() -> FakeClaudeGateway:
    return FakeClaudeGateway()


@pytest.fixture
def prompt(tmp_path) -> StubPrompt:
    return StubPrompt(tmp_path)


@pytest.fixture
def policy(base_config: JarvisConfig, tmp_path) -> WorkerPolicy:
    access = AccessConfig(deny_read=[])
    workers = base_config.workers.model_copy(update={"trusted_folders": []})
    paths = base_config.paths.model_copy(
        update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
    )
    return WorkerPolicy(access, workers, paths, tmp_path)


@pytest.fixture
def session(gateway, prompt, base_config: JarvisConfig, tmp_path, policy) -> ReflectionSession:
    return ReflectionSession(
        gateway,
        base_config.reflection,
        StubTools(),
        prompt,
        tmp_path / "wiki",
        summarise,
        deny=policy.deny(),
        settings=policy.write("read", writes=False),
    )


async def test_think_opens_the_reflect_role_and_returns_the_result(
    session, gateway, base_config, tmp_path, policy
):
    gateway.script("reflect", [RESULT])
    assert await session.think("[Tasks]: none") == RESULT
    [opened] = gateway.opens
    assert opened["role"] == "reflect"
    assert opened["effort"] == base_config.reflection.effort
    assert opened["tools"] == ["Read", "Glob", "Grep"]
    assert opened["read_roots"] == [tmp_path / "wiki"]
    assert opened["deny"] == policy.deny()
    assert opened["settings"] == policy.write("read", writes=False)
    assert opened["mcp_tools"] == ["pass_thought"]
    assert gateway.sessions[0].prompts == ["[Tasks]: none"]


async def test_later_messages_reuse_the_session(session, gateway):
    gateway.script("reflect", [RESULT], [RESULT])
    await session.think("one")
    await session.think("two")
    assert len(gateway.opens) == 1
    assert gateway.sessions[0].prompts == ["one", "two"]
    assert session.snapshot().lines == ["one", "two"]


async def test_note_joins_the_history(session, gateway):
    gateway.script("reflect", [RESULT])
    await session.think("one")
    session.note("[Reflection]: you passed background thought R-1: x")
    assert session.snapshot().lines[-1].startswith("[Reflection]")


async def test_connection_trouble_drops_the_session_and_the_next_message_reopens_it(
    session, gateway, prompt
):
    gateway.script("reflect", [RESULT], [Fail(ConnectionTroubleError("down"))])
    gateway.script("reflect", [RESULT])
    await session.think("one")
    with pytest.raises(ConnectionTroubleError):
        await session.think("two")
    assert gateway.sessions[0].closed
    await session.think("three")
    assert len(gateway.opens) == 2
    assert prompt.calls[1][2] == ["one"]


async def test_rotate_closes_the_session_and_clears_the_history(session, gateway):
    gateway.script("reflect", [RESULT])
    await session.think("one")
    await session.rotate()
    assert gateway.sessions[0].closed
    state = session.snapshot()
    assert state.lines == [] and state.summary is None


async def test_restore_sets_the_history_a_new_session_carries(session, gateway, prompt):
    session.restore(HandoverState(summary="earlier", lines=["a", "b"], pending=[]))
    gateway.script("reflect", [RESULT])
    await session.think("one")
    assert prompt.calls[0][1:] == ("earlier", ["a", "b"])
