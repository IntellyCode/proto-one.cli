import asyncio
import time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import WorkerStep
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.workers.task_worker import REPAIR_PROMPT, TaskWorker
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Hold, RunTool
from tests.workers.samples import ANSWER, answer_reply, echoed, long_reply, reply, running

BUDGETS = {"low": 5.0, "medium": 10.0, "high": 20.0}
BRIEF = "Question: What does the wiki say about ambiguity aversion?"


@pytest.fixture
async def bus() -> EventBus:
    return EventBus(asyncio.get_running_loop())


async def until(condition):
    async with asyncio.timeout(1.0):
        while not condition():
            await asyncio.sleep(0)


async def run_tool(data: dict) -> None:
    """Does nothing for the tool call."""


@pytest.mark.parametrize("effort", ["low", "medium", "high"])
async def test_each_task_opens_a_confined_worker_session_at_its_effort(
    effort, config: JarvisConfig, context, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    wiki = config.paths.wiki_dir
    worker = TaskWorker(gateway, context, config.workers, wiki, policy, bus=bus)
    await worker.run(running(effort=effort))
    max_budget_usd = BUDGETS[effort]
    prompt = (await context(running())).system_prompt_path
    [opened] = gateway.opens
    server = opened.pop("worker_mcp")
    assert server["name"] == "jarvis"
    assert opened == {
        "role": "worker",
        "effort": effort,
        "job_id": "K-1",
        "system_prompt": prompt,
        "cwd": wiki,
        "tools": ["Read", "Glob", "Grep", "WebSearch", "WebFetch"],
        "read_roots": [wiki, *policy.trusted()],
        "write_roots": [],
        "writes": False,
        "trusted": False,
        "settings": policy.write("K-1", writes=False),
        "deny": policy.deny(),
        "loop_guard": True,
        "max_budget_usd": max_budget_usd,
        "model": None,
        "persist": True,
        "session_id": "s-1",
        "replay": True,
    }


async def test_the_worker_session_carries_the_think_tool(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    await TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus).run(running())
    server = gateway.opens[0]["worker_mcp"]
    assert server["name"] == "jarvis"
    assert server["type"] == "sdk"


async def test_the_brief_is_built_once_per_task(config, tmp_path, policy, bus):
    calls: list[str] = []
    prompt = tmp_path / "worker.md"
    prompt.write_text("Worker prompt.")

    async def context(request):
        calls.append(request.task_id)
        return SimpleNamespace(
            system_prompt_path=prompt,
            prompt=BRIEF,
            injected_ids=["M-1"],
        )

    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed("[Jarvis] More on the second page.", answer_reply(cost=0.2)),
    )
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running("K-1"))
    await worker.run(running("K-1").model_copy(update={"round": 2}), "More on the second page.")
    assert calls == ["K-1"]


async def test_web_tools_are_absent_without_allow_web(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    workers = config.workers.model_copy(update={"allow_web": False})
    await TaskWorker(gateway, context, workers, tmp_path, policy, bus=bus).run(running())
    assert gateway.opens[0]["tools"] == ["Read", "Glob", "Grep"]


async def test_valid_reply_fills_the_record(config: JarvisConfig, context, tmp_path, policy, bus):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply(cost=0.3)))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    record = await worker.run(running())
    assert record.speech == ANSWER["speech"]
    assert record.detail == ANSWER["detail"]
    assert record.sources == ANSWER["sources"]
    assert record.cost_usd == 0.3
    assert record.injected_ids == ["M-1"]
    assert record.status == "running"
    [session] = gateway.sessions
    assert session.prompts == ["Question: What does the wiki say about ambiguity aversion?"]
    assert not session.closed


async def test_the_session_stays_open_after_the_answer(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running())
    [session] = gateway.sessions
    assert not session.closed
    assert worker.session("K-1").opened


async def test_invalid_reply_gets_one_repair_query(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        echoed(BRIEF, reply("No JSON here.", cost=0.2)),
        echoed(REPAIR_PROMPT, answer_reply(cost=0.1)),
    )
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    record = await worker.run(running())
    assert record.speech == ANSWER["speech"]
    assert record.cost_usd == pytest.approx(0.3)
    assert gateway.sessions[0].prompts[1] == REPAIR_PROMPT


async def test_second_invalid_reply_raises(config: JarvisConfig, context, tmp_path, policy, bus):
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        echoed(BRIEF, reply("No JSON here.")),
        echoed(REPAIR_PROMPT, reply('{"speech": "half"}')),
    )
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    with pytest.raises(ValidationError):
        await worker.run(running())
    [session] = gateway.sessions
    assert len(session.prompts) == 2
    assert not session.closed


async def test_interrupt_reaches_the_running_session(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, long_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    run = asyncio.create_task(worker.run(running()))
    await until(lambda: worker.session("K-1") is not None and worker.session("K-1").busy)
    await worker.interrupt("K-1")
    run.cancel()
    await asyncio.wait([run])
    [session] = gateway.sessions
    assert session.interrupts == 1
    assert not session.closed
    await worker.interrupt("K-1")


async def test_close_idle_closes_only_sessions_past_the_idle_time_and_not_busy(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    gateway.script("worker", echoed(BRIEF, [Hold()]))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running("K-1"))
    holding = asyncio.create_task(worker.run(running("K-2")))
    await until(lambda: worker.session("K-2") is not None and worker.session("K-2").busy)
    assert await worker.close_idle(time.time()) == []
    now = time.time() + config.workers.idle_close_s + 1
    assert await worker.close_idle(now) == ["K-1"]
    assert not worker.session("K-1").opened
    assert worker.session("K-2").opened
    holding.cancel()
    async with asyncio.timeout(1.0):
        await asyncio.wait([holding])
    await worker.interrupt("K-2")


def policy_for(config: JarvisConfig, tmp_path, repo, deny=()) -> WorkerPolicy:
    workers = config.workers.model_copy(update={"deny_read": list(deny), "trusted_folders": []})
    paths = config.paths.model_copy(
        update={"data_dir": repo / "data", "config_dir": repo / "config"}
    )
    return WorkerPolicy(workers, paths, tmp_path)


async def test_a_task_writing_in_jarvis_carries_the_filtered_deny(
    config, context, tmp_path, bus
):
    repo = tmp_path / "jarvis"
    (repo / "data").mkdir(parents=True)
    policy = policy_for(config, tmp_path, repo, ["**/.env"])
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running().model_copy(update={"writes": [str(repo)]}))
    opened = gateway.opens[0]
    assert opened["deny"] == ["**/.env"]
    assert "jarvis.db*" not in opened["settings"].read_text()


async def test_a_task_writing_in_jarvis_reads_the_repository(
    config, context, tmp_path, bus
):
    repo = tmp_path / "jarvis"
    repo.mkdir()
    policy = policy_for(config, tmp_path, repo)
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running().model_copy(update={"cwd": str(repo), "writes": [str(repo)]}))
    opened = gateway.opens[0]
    assert repo in opened["read_roots"]
    assert opened["trusted"] is True


async def test_each_step_is_published_and_kept(config, context, tmp_path, policy, bus):
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        echoed(BRIEF, [RunTool("Read", run_tool, {"file_path": "/notes/a.md"}), *answer_reply()]),
    )
    steps = aiter(bus.subscribe(WorkerStep))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running().model_copy(update={"core": "Core 1"}))
    event = await asyncio.wait_for(anext(steps), 1.0)
    assert (event.task_id, event.core, event.line) == ("K-1", "Core 1", "Read /notes/a.md")
    [(ts, line)] = worker.steps["K-1"]
    assert line == "Read /notes/a.md" and ts == event.ts
