import asyncio

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import ExchangeRecorded, HandoverState, Thought, TurnRecord, TurnRecorded
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.reflection.reflector import Reflector
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Hold
from tests.fakes.owner import owner
from tests.reflection.fakes import FakeTasks, FakeThoughtStore, FakeTurns, thought

RESULT = RunResult(
    session_id="s-1",
    num_turns=1,
    cost_usd=0.01,
    stop_reason="end_turn",
    is_error=False,
    result="",
    context_tokens=1000,
)


class NoCalibration:
    """`Calibration` stand-in with no parts."""

    async def blocks(self) -> list[str]:
        """Returns no parts."""
        return []


async def no_blocks() -> list[str]:
    return []


async def no_summary(summary, lines, label):
    return None


async def no_recall(query, since, until) -> str:
    return ""


async def until(condition):
    async with asyncio.timeout(2.0):
        while not condition():
            await asyncio.sleep(0.01)


def make(config: JarvisConfig, tmp_path) -> tuple[Reflector, FakeClaudeGateway, EventBus]:
    run = tmp_path / "run"
    prompts = PromptLibrary(config.paths.config_dir / "prompts", run, owner(), "Jarvis")
    paths = config.paths.model_copy(update={"data_dir": tmp_path})
    workers = config.workers.model_copy(update={"trusted_folders": []})
    gateway = FakeClaudeGateway()
    bus = EventBus(asyncio.get_running_loop())
    reflector = Reflector(
        config.model_copy(update={"paths": paths}),
        WorkerPolicy(AccessConfig(deny_read=[]), workers, paths, tmp_path),
        gateway,
        bus,
        FakeThoughtStore(),
        NoCalibration(),
        FakeTasks(),
        prompts,
        lambda: "",
        no_blocks,
        no_summary,
        no_recall,
        turns=FakeTurns(),
    )
    return reflector, gateway, bus


async def test_a_reload_carries_the_queued_thoughts_and_the_task_subscriptions(
    base_config: JarvisConfig, tmp_path
):
    reflector, _, _ = make(base_config, tmp_path)
    reflector.restore(
        HandoverState(
            summary="earlier",
            lines=["a"],
            pending=[thought("R-1").model_dump_json()],
            subscribed=["K-7"],
        ),
        "C-1",
    )
    state = reflector.snapshot()
    assert state.subscribed == ["K-7"]
    assert [Thought.model_validate_json(raw).thought_id for raw in state.pending] == ["R-1"]
    assert (state.summary, state.lines) == ("earlier", ["a"])


async def test_a_reload_carries_the_unread_room_lines(base_config: JarvisConfig, tmp_path):
    first, gateway, bus = make(base_config, tmp_path)
    gateway.script("reflect", [Hold()])
    first.start()
    try:
        record = TurnRecord.model_construct(
            turn_id="T-2",
            conversation_id="C-1",
            speaker="assistant",
            was_interrupted=True,
            interrupted_clause_text="It is from 2021.",
            text="It is from 2021. And so on.",
        )
        bus.publish(TurnRecorded(ts=1.0, record=record))
        bus.publish(
            ExchangeRecorded(
                ts=1.0, conversation_id="C-1", turn_id="T-1", lines=["[Person: Maya]: Hello."]
            )
        )
        await until(lambda: len(first.snapshot().room) == 2)
        state = first.snapshot()
    finally:
        await first.close()
    assert state.room == [
        "[Said aloud]: The answer was cut off at: It is from 2021.",
        "[Person: Maya]: Hello.",
    ]
    second, gateway2, bus2 = make(base_config, tmp_path)
    gateway2.script("reflect", [RESULT])
    second.start()
    try:
        second.restore(state, "C-1")
        bus2.publish(
            ExchangeRecorded(
                ts=2.0, conversation_id="C-1", turn_id="T-3", lines=["[Said aloud]: Hi."]
            )
        )
        await until(lambda: gateway2.sessions and gateway2.sessions[0].prompts)
        [prompt] = gateway2.sessions[0].prompts
    finally:
        await second.close()
    assert "The answer was cut off at: It is from 2021." in prompt
    assert "[Person: Maya]: Hello." in prompt
