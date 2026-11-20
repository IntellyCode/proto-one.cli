import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from claude_agent_sdk import tool

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import FoundFiles, HandoverState, WorkerNotice, WorkerStream
from jarvis.sdk.read_check import ReadCheck
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.workers.task_worker import REPAIR_PROMPT, SEED_PROMPT, TaskWorker
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Hold, RunTool
from tests.workers.samples import ANSWER, answer_reply, echoed, reply, running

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


def answered(tokens: int, cost: float = 0.1) -> list[SdkMessage]:
    """`answer_reply` whose final result reports `tokens` of context."""
    messages = answer_reply(cost)
    messages[-1] = messages[-1].model_copy(update={"context_tokens": tokens})
    return messages


async def notes(summary, lines, job_id):
    """A summary the companion's handover folds the earlier lines into."""
    return "notes"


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
        "tools": ["Read", "Glob", "Grep", "Agent", "WebSearch", "WebFetch"],
        "read_roots": [wiki, *policy.trusted()],
        "write_roots": [],
        "writes": False,
        "trusted": False,
        "settings": policy.write("K-1", writes=False),
        "deny": policy.deny(),
        "mcp_tools": ["think"],
        "loop_guard": True,
        "chrome": None,
        "max_budget_usd": max_budget_usd,
        "model": None,
        "auto_compact": True,
        "tool_search": config.workers.tool_search,
        "plugins": [],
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


async def test_web_tools_are_absent_without_allow_web(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    workers = config.workers.model_copy(update={"allow_web": False})
    await TaskWorker(gateway, context, workers, tmp_path, policy, bus=bus).run(running())
    assert gateway.opens[0]["tools"] == ["Read", "Glob", "Grep", "Agent"]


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
    assert await worker.close_idle(time.time(), set(), set()) == []
    now = time.time() + config.workers.idle_close_s + 1
    assert await worker.close_idle(now, set(), set()) == ["K-1"]
    assert not worker.session("K-1").opened
    assert worker.session("K-2").opened
    holding.cancel()
    async with asyncio.timeout(1.0):
        await asyncio.wait([holding])
    await worker.interrupt("K-2")


async def test_a_held_session_closes_after_the_held_time(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    assert config.workers.idle_close_s < config.workers.held_close_s
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running("K-1"))
    await worker.run(running("K-2"))
    now = time.time() + config.workers.idle_close_s + 1
    assert await worker.close_idle(now, {"K-1"}, set()) == ["K-2"]
    assert worker.session("K-1").opened
    assert not worker.session("K-2").opened
    now = time.time() + config.workers.held_close_s + 1
    assert await worker.close_idle(now, {"K-1"}, set()) == ["K-1"]


async def test_a_session_with_a_shown_panel_stays_open(
    config, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running("K-1"))
    now = time.time()
    worker.session("K-1").last_activity = now - config.workers.idle_close_s - 60
    assert await worker.close_idle(now, set(), {"K-1"}) == []
    assert worker.session("K-1").opened
    assert await worker.close_idle(now, set(), set()) == ["K-1"]
    assert not worker.session("K-1").opened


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


async def test_a_task_options_keep_the_read_rules_of_the_task(
    config, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    record = running()
    await worker.run(record)
    assert worker.read_check(record.task_id) is not None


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
    check = ReadCheck([tmp_path], [], tmp_path)
    [think] = [
        definition
        for definition in worker._tools(running(), False, check)
        if definition.name == "think"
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
        definition
        for definition in worker._tools(running(), False, ReadCheck([tmp_path], [], tmp_path))
        if definition.name == "recall_deep"
    ]
    result = await search.handler({"query": "urns", "since": "2026-11-01"})
    assert calls == [("urns", "2026-11-01", None, {"owner": "known"}, running().question)]
    assert result == {"content": [{"type": "text", "text": text}]}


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
        definition
        for definition in worker._tools(running(), False, ReadCheck([tmp_path], [], tmp_path))
        if definition.name == "find_files"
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
    assert "The lead's latest message to you: Use 2019." in prompt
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


async def test_an_owner_started_task_carries_the_mac_tools(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    async def look(args: dict) -> dict:
        return {"content": []}

    async def chrome() -> bool:
        return True

    mac_tool = tool("mac_read", "Reads an app's data.", {"type": "object"})(look)
    received: list[tuple] = []

    def mac_tools(task_id, core):
        received.append((task_id, core))
        return [mac_tool]

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        chrome=chrome,
        mac_tools=mac_tools,
    )
    record = running().model_copy(update={"owner_started": True, "core": "Core 1"})
    await worker.run(record)
    assert received == [(record.task_id, record.core)]
    opened = gateway.opens[0]
    assert "mac_read" in opened["mcp_tools"]
    assert opened["chrome"] is chrome


async def test_a_screen_task_carries_the_screen_tools(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    async def look(args: dict) -> dict:
        return {"content": []}

    mac_tool = tool("mac_read", "Reads an app's data.", {"type": "object"})(look)
    screen_tool = tool("look_at_screen", "Looks.", {"type": "object"})(look)

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        mac_tools=lambda task_id, core: [mac_tool],
        screen_tools=lambda task_id, core: [screen_tool],
    )
    record = running().model_copy(
        update={"owner_started": True, "screen": True, "core": "Core 1"}
    )
    await worker.run(record)
    opened = gateway.opens[0]
    assert "mac_read" in opened["mcp_tools"]
    assert "look_at_screen" in opened["mcp_tools"]


async def test_a_screen_task_round_carries_the_owners_screen(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    view = [{"type": "text", "text": "The screen."}, {"type": "image", "source": {}}]

    async def screen_view(task_id: str, core: str | None) -> list[dict]:
        return view

    gateway = FakeClaudeGateway()
    gateway.script("worker", answer_reply())
    worker = TaskWorker(
        gateway, context, config.workers, tmp_path, policy, bus=bus, screen_view=screen_view
    )
    record = running().model_copy(
        update={"owner_started": True, "screen": True, "core": "Core 1"}
    )
    await worker.run(record)
    prompt = gateway.sessions[0].prompts[0]
    assert prompt[1:] == view
    assert prompt[0]["type"] == "text"


async def test_a_screen_flag_without_the_owner_carries_no_tools(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    async def look(args: dict) -> dict:
        return {"content": []}

    mac_tool = tool("mac_read", "Reads an app's data.", {"type": "object"})(look)
    screen_tool = tool("look_at_screen", "Looks.", {"type": "object"})(look)

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        mac_tools=lambda task_id, core: [mac_tool],
        screen_tools=lambda task_id, core: [screen_tool],
    )
    record = running().model_copy(update={"owner_started": False, "screen": True})
    await worker.run(record)
    assert gateway.opens[0]["mcp_tools"] == ["think"]


async def test_a_task_the_owner_did_not_start_carries_none(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    async def look(args: dict) -> dict:
        return {"content": []}

    async def chrome() -> bool:
        return True

    mac_tool = tool("mac_read", "Reads an app's data.", {"type": "object"})(look)
    received: list[tuple] = []

    def mac_tools(task_id, core):
        received.append((task_id, core))
        return [mac_tool]

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        chrome=chrome,
        mac_tools=mac_tools,
    )
    await worker.run(running().model_copy(update={"owner_started": False}))
    assert received == []
    assert gateway.opens[0]["mcp_tools"] == ["think"]
    assert gateway.opens[0]["chrome"] is None


async def test_a_task_outside_a_conversation_carries_none(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    async def look(args: dict) -> dict:
        return {"content": []}

    async def chrome() -> bool:
        return True

    mac_tool = tool("mac_read", "Reads an app's data.", {"type": "object"})(look)
    received: list[tuple] = []

    def mac_tools(task_id, core):
        received.append((task_id, core))
        return [mac_tool]

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        chrome=chrome,
        mac_tools=mac_tools,
    )
    await worker.run(
        running().model_copy(update={"owner_started": True, "conversation_id": None})
    )
    assert received == []
    assert gateway.opens[0]["mcp_tools"] == ["think"]
    assert gateway.opens[0]["chrome"] is None


async def test_ask_lead_adds_the_feed_entry_and_asks(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    notices = aiter(bus.subscribe(WorkerNotice))
    await worker.ask_lead("K-1", "Core 1", "Fine?", "Q-9")
    [entry] = worker.feed.entries("K-1")
    assert (entry.kind, entry.text) == ("question", "Fine?")
    notice = await asyncio.wait_for(anext(notices), 1.0)
    assert notice.question_id == "Q-9"


async def test_an_owned_task_carries_the_show_tools(config, context, tmp_path, policy, bus):
    async def look(args: dict) -> dict:
        return {"content": []}

    panel_tool = tool("reopen_panel", "Brings the panel back.", {"type": "object"})(look)
    received: list[tuple] = []

    def show_tools(task_id, label, check):
        received.append((task_id, label, check))
        return [panel_tool]

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        show_tools=show_tools,
    )
    await worker.run(running().model_copy(update={"owner_started": True, "core": "Core 1"}))
    assert gateway.opens[0]["mcp_tools"] == ["think", "reopen_panel"]
    [(task_id, label, check)] = received
    assert (task_id, label) == ("K-1", "Core 1")
    assert isinstance(check, ReadCheck)


async def test_the_show_tool_check_follows_the_worker_read_roots(
    config, context, tmp_path, policy, bus
):
    checks: list[ReadCheck] = []

    def show_tools(task_id, label, check):
        checks.append(check)
        return []

    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        tmp_path,
        policy,
        bus=bus,
        show_tools=show_tools,
    )
    await worker.run(running().model_copy(update={"owner_started": True}))
    [check] = checks
    assert await check.reason("/etc/passwd")


async def test_a_companion_hands_over_and_the_next_round_carries_the_missed_lines(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    started = asyncio.Event()
    release = asyncio.Event()

    async def summarise(summary, lines, job_id):
        started.set()
        await release.wait()
        return "notes"

    workers = config.workers.model_copy(
        update={"carry_verbatim": 70, "handover_at": 100, "force_at": 200, "context_window": 400}
    )
    gateway = FakeClaudeGateway()
    gateway.script(
        "worker", echoed(BRIEF, answered(100)), echoed("[Lead] More.", answer_reply())
    )
    gateway.script("worker", answer_reply(), answer_reply())
    worker = TaskWorker(
        gateway, context, workers, tmp_path, policy, bus=bus, summarise=summarise
    )
    record = running().model_copy(update={"persistent": True})
    await worker.run(record)
    await until(started.is_set)
    second = asyncio.create_task(worker.run(record.model_copy(update={"round": 2}), "More.", []))
    await until(lambda: gateway.sessions[0].prompts[-1] == "[Lead] More.")
    async with asyncio.timeout(1.0):
        await second
    release.set()
    old = worker.session("K-1")
    await until(lambda: worker.session("K-1") is not old)
    await until(lambda: gateway.sessions[0].closed)
    seeded = gateway.sessions[1]
    assert seeded.prompts == [
        SEED_PROMPT.format(
            brief=BRIEF, summary="notes", lines=f"[You] {json.dumps(ANSWER)}"
        )
    ]
    await worker.run(record.model_copy(update={"round": 3}), "And another.", [])
    prompt = seeded.prompts[1]
    assert prompt.startswith(
        "[Lead] The latest stretch of your work, which this session lacks:\n"
    )
    assert "[Lead] More." in prompt
    assert f"[You] {json.dumps(ANSWER)}" in prompt
    assert prompt.endswith("\n\n[Lead] And another.")
    await worker.close("K-1")


async def test_a_companion_keeps_its_session_past_the_idle_time(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    assert config.workers.idle_close_s < config.workers.persistent_idle_s
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway, context, config.workers, tmp_path, policy, bus=bus, summarise=notes
    )
    await worker.run(running("K-1").model_copy(update={"persistent": True}))
    await worker.run(running("K-2"))
    now = time.time() + config.workers.idle_close_s + 1
    assert await worker.close_idle(now, set(), set(), {"K-1"}) == ["K-2"]
    assert worker.session("K-1").opened
    now = time.time() + config.workers.persistent_idle_s + 1
    assert await worker.close_idle(now, set(), set(), {"K-1"}) == ["K-1"]
    assert not worker.session("K-1").opened


async def test_a_companion_with_never_stays_open(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    workers = config.workers.model_copy(update={"persistent_idle_s": "never"})
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, workers, tmp_path, policy, bus=bus, summarise=notes)
    await worker.run(running().model_copy(update={"persistent": True}))
    now = time.time() + 1_000_000
    assert await worker.close_idle(now, set(), set(), {"K-1"}) == []
    assert worker.session("K-1").opened


async def test_a_snapshot_returns_the_state_a_restore_kept(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    worker = TaskWorker(
        FakeClaudeGateway(), context, config.workers, tmp_path, policy, bus=bus,
        summarise=notes,
    )
    state = HandoverState(
        summary="earlier", lines=["[Person] hi"], pending=["[You] late"]
    )
    worker.restore("K-1", state)
    assert worker.snapshot("K-1") == state


async def test_a_companion_session_turns_auto_compaction_off_and_takes_its_budget(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway, context, config.workers, tmp_path, policy, bus=bus, summarise=notes
    )
    await worker.run(running().model_copy(update={"persistent": True}))
    opened = gateway.opens[0]
    assert opened["auto_compact"] is False
    assert opened["max_budget_usd"] == config.workers.persistent_budget_usd


async def test_warm_opens_the_companions_recorded_session(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", answer_reply())
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.warm(running().model_copy(update={"round": 2}))
    [opened] = gateway.opens
    assert opened["resume"] == "s-1"
    assert worker.session("K-1").opened


async def test_a_warm_up_error_leaves_the_session_for_the_next_round(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.available = False
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.warm(running())
    assert not worker.session("K-1").opened


async def test_drop_closes_the_companions_handover_and_forgets_it(
    config: JarvisConfig, context, tmp_path, policy, bus
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway, context, config.workers, tmp_path, policy, bus=bus, summarise=notes
    )
    await worker.run(running().model_copy(update={"persistent": True}))
    await worker.drop("K-1")
    assert worker.session("K-1") is None
    assert worker.snapshot("K-1") == HandoverState(summary=None, lines=[], pending=[])
    assert gateway.sessions[0].closed




async def test_every_session_of_the_worker_opens_with_the_plugins(
    config: JarvisConfig, context, policy, bus, tmp_path
):
    gateway = FakeClaudeGateway()
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        config.paths.wiki_dir,
        policy,
        bus=bus,
        plugins=lambda: [tmp_path],
    )
    await worker.run(running())
    [opened] = gateway.opens
    assert opened["plugins"] == [tmp_path]
