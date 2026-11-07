import asyncio

import pytest
from pydantic import ValidationError

from jarvis.config import JarvisConfig
from jarvis.workers.task_worker import REPAIR_PROMPT, TaskWorker
from tests.fakes import FakeClaudeGateway
from tests.workers.samples import ANSWER, answer_reply, long_reply, reply, running

LIMITS = {"low": (12, 5.0, 15), "medium": (25, 10.0, 30), "high": (40, 20.0, 50)}


@pytest.mark.parametrize("effort", ["low", "medium", "high"])
async def test_each_task_opens_a_confined_worker_session_at_its_effort(
    effort, config: JarvisConfig, context
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", answer_reply())
    wiki = config.paths.wiki_dir
    worker = TaskWorker(gateway, context, config.workers, wiki)
    await worker.run(running(effort=effort))
    max_turns, max_budget_usd, tool_cap = LIMITS[effort]
    prompt = (await context(running())).system_prompt_path
    assert gateway.opens == [
        {
            "role": "worker",
            "effort": effort,
            "job_id": "K-1",
            "system_prompt": prompt,
            "cwd": wiki,
            "max_turns": max_turns,
            "tools": ["Read", "Glob", "Grep", "WebSearch", "WebFetch"],
            "confine": [wiki],
            "tool_cap": tool_cap,
            "max_budget_usd": max_budget_usd,
            "stateless": True,
        }
    ]


async def test_web_tools_are_absent_without_allow_web(config: JarvisConfig, context, tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("worker", answer_reply())
    workers = config.workers.model_copy(update={"allow_web": False})
    await TaskWorker(gateway, context, workers, tmp_path).run(running())
    assert gateway.opens[0]["tools"] == ["Read", "Glob", "Grep"]


async def test_valid_reply_fills_the_record(config: JarvisConfig, context, tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("worker", answer_reply(cost=0.3))
    record = await TaskWorker(gateway, context, config.workers, tmp_path).run(running())
    assert record.speech == ANSWER["speech"]
    assert record.detail == ANSWER["detail"]
    assert record.sources == ANSWER["sources"]
    assert record.cost_usd == 0.3
    assert record.injected_ids == ["M-1"]
    assert record.status == "running"
    [session] = gateway.sessions
    assert session.prompts == ["Question: What does the wiki say about ambiguity aversion?"]
    assert session.closed


async def test_invalid_reply_gets_one_repair_query(config: JarvisConfig, context, tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("worker", reply("No JSON here.", cost=0.2), answer_reply(cost=0.1))
    record = await TaskWorker(gateway, context, config.workers, tmp_path).run(running())
    assert record.speech == ANSWER["speech"]
    assert record.cost_usd == pytest.approx(0.3)
    assert gateway.sessions[0].prompts[1] == REPAIR_PROMPT


async def test_second_invalid_reply_raises(config: JarvisConfig, context, tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("worker", reply("No JSON here."), reply('{"speech": "half"}'))
    worker = TaskWorker(gateway, context, config.workers, tmp_path)
    with pytest.raises(ValidationError):
        await worker.run(running())
    [session] = gateway.sessions
    assert len(session.prompts) == 2
    assert session.closed


async def test_interrupt_reaches_the_running_session(config: JarvisConfig, context, tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("worker", long_reply())
    worker = TaskWorker(gateway, context, config.workers, tmp_path)
    run = asyncio.create_task(worker.run(running()))
    while not gateway.sessions:
        await asyncio.sleep(0)
    await worker.interrupt("K-1")
    run.cancel()
    await asyncio.wait([run])
    [session] = gateway.sessions
    assert session.interrupts == 1
    assert session.closed
    await worker.interrupt("K-1")
