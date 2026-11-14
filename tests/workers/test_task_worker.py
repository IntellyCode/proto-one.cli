import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import FoundFiles, WorkerStream
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.workers.task_worker import REPAIR_PROMPT, THINK_DESCRIPTION, TaskWorker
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


class ResumeFails(FakeClaudeGateway):
    """A gateway whose resume records the open and raises the CLI's missing-session error."""

    async def open(self, role, effort, job_id, **option_kwargs):
        """Records the open and raises the missing-session error on resume."""
        if "resume" in option_kwargs:
            self.opens.append(
                {"role": role, "effort": effort, "job_id": job_id, **option_kwargs}
            )
            raise RuntimeError("No conversation found with session ID: s-1")
        return await super().open(role, effort, job_id, **option_kwargs)


class Search:
    """Returns an empty result and records the folders each find call keeps its hits in."""

    def __init__(self) -> None:
        self.inside: list[Path] | None = None

    async def find(
        self, words: str, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Records the folders and returns an empty result."""
        self.inside = inside
        return FoundFiles(entries=[], total=0, status="complete")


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
        "mcp_tools": ["think"],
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
    access = AccessConfig(deny_read=list(deny))
    workers = config.workers.model_copy(update={"trusted_folders": []})
    paths = config.paths.model_copy(
        update={"data_dir": repo / "data", "config_dir": repo / "config"}
    )
    return WorkerPolicy(access, workers, paths, tmp_path)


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
    stream = aiter(bus.subscribe(WorkerStream))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running().model_copy(update={"core": "Core 1"}))
    async with asyncio.timeout(1.0):
        event = await anext(stream)
        while event.kind != "call":
            event = await anext(stream)
    assert (event.task_id, event.core, event.text) == ("K-1", "Core 1", "Read /notes/a.md")
    [(ts, line)] = worker.steps["K-1"]
    assert line == "Read /notes/a.md" and ts == event.ts


async def test_each_stream_entry_reaches_the_feed_and_the_bus(
    config, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        echoed(
            BRIEF,
            [
                RunTool("Read", run_tool, {"file_path": "/n/a.md"}),
                ToolOutcome(tool_use_id="", text="1\tline", is_error=False),
                *answer_reply(),
            ],
        ),
    )
    stream = aiter(bus.subscribe(WorkerStream))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running())
    entries = worker.feed.entries("K-1")
    assert [entry.kind for entry in entries] == ["prompt", "call", "result", "text"]
    assert [entry.seq for entry in entries] == [1, 2, 3, 4]
    async with asyncio.timeout(1.0):
        events = [await anext(stream) for _ in range(4)]
    assert [(event.kind, event.text) for event in events] == [
        (entry.kind, entry.text) for entry in entries
    ]


async def test_a_think_question_joins_the_stream(config, context, tmp_path, policy, bus):
    gateway = FakeClaudeGateway()
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    [think] = [
        definition for definition in worker._tools(running()) if definition.name == "think"
    ]
    gateway.script(
        "worker",
        echoed(
            BRIEF,
            [
                RunTool("mcp__jarvis__think", think.handler, {"question": "Which year?"}),
                *answer_reply(),
            ],
        ),
    )
    await worker.run(running())
    entries = worker.feed.entries("K-1")
    kinds = [entry.kind for entry in entries]
    question = kinds.index("question")
    call = kinds.index("call")
    assert question < call
    assert entries[question].text == "Which year?"
    assert entries[call].text.startswith("mcp__jarvis__think")


async def test_last_step_reads_the_latest_call(config, context, tmp_path, policy, bus):
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker",
        echoed(
            BRIEF,
            [
                RunTool("Read", run_tool, {"file_path": "/notes/a.md"}),
                RunTool("Grep", run_tool, {"pattern": "budget", "path": "/notes"}),
                *answer_reply(),
            ],
        ),
    )
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running())
    assert worker.last_step("K-1")[1] == "Grep budget in /notes"


async def test_two_tasks_with_different_questions_carry_the_same_tools(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    async def recall(query, since, until, present, turn_text):
        return "[Memory]: M-1 | fact | 0 s ago | confidence 0.70 | Two urns."

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        recall=recall,
        search=Search(),
    )
    await worker.run(
        running("K-1").model_copy(update={"question": "Change the parser to read the new format."})
    )
    await worker.run(
        running("K-2", session_id="s-2").model_copy(
            update={"question": "Write the urn notes into notes/urns.md."}
        )
    )
    first, second = gateway.opens
    assert first["tools"] == second["tools"]
    assert first["mcp_tools"] == second["mcp_tools"] == [
        "think",
        "recall_deep",
        "find_files",
        "list_folder",
    ]


async def test_a_worker_with_recall_carries_think_and_recall_deep(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    async def recall(query, since, until, present, turn_text):
        return "[Memory]: M-1 | fact | 0 s ago | confidence 0.70 | Two urns."

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway, context, config.workers, tmp_path, policy, bus=bus, recall=recall
    )
    await worker.run(running())
    assert gateway.opens[0]["mcp_tools"] == ["think", "recall_deep"]


async def test_recall_deep_searches_with_the_bands_of_the_task_turn(
    config: JarvisConfig, tmp_path, policy, bus
):
    prompt = tmp_path / "worker.md"
    prompt.write_text("Worker prompt.")
    text = "[Memory]: M-1 | fact | 0 s ago | confidence 0.70 | Two urns."
    calls: list[tuple] = []

    async def context(request):
        return SimpleNamespace(
            system_prompt_path=prompt,
            prompt=BRIEF,
            injected_ids=[],
            present={"owner": "known"},
        )

    async def recall(query, since, until, present, turn_text):
        calls.append((query, since, until, present, turn_text))
        return text

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway, context, config.workers, tmp_path, policy, bus=bus, recall=recall
    )
    await worker.run(running())
    [search] = [
        definition for definition in worker._tools(running()) if definition.name == "recall_deep"
    ]
    result = await search.handler({"query": "urns", "since": "2026-11-01"})
    assert calls == [("urns", "2026-11-01", None, {"owner": "known"}, running().question)]
    assert result == {"content": [{"type": "text", "text": text}]}


async def test_a_worker_without_recall_serves_think_alone(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running())
    assert [definition.name for definition in worker._tools(running())] == ["think"]


async def test_a_worker_with_search_carries_find_files_over_its_readable_folders(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    search = Search()
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway, context, config.workers, tmp_path, policy, bus=bus, search=search
    )
    await worker.run(running())
    assert gateway.opens[0]["mcp_tools"] == ["think", "find_files", "list_folder"]
    [find_files] = [
        definition for definition in worker._tools(running()) if definition.name == "find_files"
    ]
    await find_files.handler({"words": "x"})
    assert search.inside == [tmp_path, *policy.trusted()]


async def test_a_session_that_fails_to_reopen_continues_in_a_fresh_one(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = ResumeFails()
    gateway.script("worker", answer_reply())
    record = running().model_copy(
        update={"round": 2, "speech": "Two figures.", "detail": "From notes.md."}
    )
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    result = await worker.run(record, "Use 2019.", [])
    assert gateway.opens[0]["resume"] == "s-1"
    fresh = gateway.opens[1]
    assert fresh["persist"] is True
    assert fresh["session_id"] != "s-1"
    assert "resume" not in fresh
    prompt = gateway.sessions[0].prompts[0]
    assert prompt.startswith(BRIEF)
    assert "This task ran before" in prompt
    assert "Two figures." in prompt
    assert "Jarvis's latest message to you: Use 2019." in prompt
    assert result.session_id == fresh["session_id"]


async def test_every_round_records_its_session_and_folder(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    record = await worker.run(running())
    assert record.session_id == "s-1"
    assert record.cwd == str(tmp_path)


def test_the_think_tool_offers_write_access():
    assert "write access" in THINK_DESCRIPTION
