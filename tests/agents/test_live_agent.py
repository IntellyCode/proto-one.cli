import asyncio
from pathlib import Path

import pytest

from jarvis.agents import Agents
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.contracts import AgentAsked, AgentFinished
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.skills.skills import Skills
from jarvis.tools import Access
from tests.agents.conftest import PROMPTS, mac_tools, standing
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner

BUDGET_USD = 0.40


async def until(condition, seconds: float = 120.0):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.2)


def rig(tmp_path: Path):
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    paths = PathsConfig(
        data_dir=tmp_path / "data",
        models_dir=tmp_path / "models",
        config_dir=tmp_path / "config",
        wiki_dir=tmp_path / "root",
    )
    paths.wiki_dir.mkdir(parents=True)
    sink = FakeRunSink()
    bus = EventBus(asyncio.get_running_loop())
    finished = bus.subscribe(AgentFinished)
    run = paths.data_dir / "run"

    def build() -> Agents:
        agents = Agents(
            config.agents.model_copy(update={"model": "haiku", "effort": "low"}),
            paths,
            ClaudeGateway(
                config.claude,
                config.budget,
                sink,
                bus,
                access=Access(
                    [paths.wiki_dir, paths.workspace_dir],
                    [],
                    config.access.deny_read,
                    paths.data_dir,
                    paths.workspace_dir,
                ),
            ),
            bus,
            owner(),
            PromptLibrary(PROMPTS, run, owner(), "Jarvis"),
            Skills(Path("/absent"), None),
            standing(tmp_path / "standing"),
            Access(
                [paths.wiki_dir, paths.workspace_dir],
                [],
                config.access.deny_read,
                paths.data_dir,
                paths.workspace_dir,
            ),
            mac_tools,
            lambda: "C1",
            "Jarvis",
            config.claude.tool_timeout_s,
        )
        agents.load()
        return agents

    return config, sink, finished, bus, build


@pytest.mark.sdk
async def test_a_haiku_agent_starts_takes_a_message_stops_and_wakes_on_a_message(tmp_path: Path):
    _, sink, finished, _, build = rig(tmp_path)
    agents = build()
    record = await agents.start(
        "Answer each message with the single word it asks for and nothing else. "
        "Your first message asks for: ready.",
        name="live",
    )
    await until(lambda: record.status in ("idle", "failed"))
    assert record.status == "idle", record.error
    assert "ready" in (record.report or "").lower()
    session_id = record.session_id
    assert session_id is not None

    await agents.message(record.agent_id, "Answer with the word: again.")
    await until(lambda: "again" in (record.report or "").lower() and record.status == "idle")

    await agents.stop(record.agent_id)
    assert record.status in ("idle", "stopped")
    await agents.message(record.agent_id, "Answer with the word: back.", sender="jarvis")
    await until(lambda: "back" in (record.report or "").lower() and record.status == "idle")
    assert record.session_id == session_id
    assert len(finished._events) == 3
    await agents.close()

    reloaded = build()
    entries = await reloaded.entries(record.agent_id)
    assert [e.sender for e in entries if e.kind == "message"] == ["owner", "jarvis"]
    spent = sum(run_.cost_usd or 0.0 for run_ in sink.runs)
    print(f"agent test cost_usd={spent:.4f}")
    assert 0 < spent < BUDGET_USD


@pytest.mark.sdk
async def test_a_haiku_agent_escalates_without_blocking_and_continues(tmp_path: Path):
    _, sink, _, bus, build = rig(tmp_path)
    asked = bus.subscribe(AgentAsked)
    agents = build()
    record = await agents.start(
        "Call the escalate tool once with the question 'Which colour?', blocking false and "
        "default 'blue'. Then report the colour you continue on in one word.",
        name="asker",
    )
    await until(lambda: record.status in ("idle", "failed"))
    assert record.status == "idle", record.error
    [event] = asked._events
    assert (event.question.question, event.question.blocking, event.question.default) == (
        "Which colour?",
        False,
        "blue",
    )
    assert "blue" in (record.report or "").lower()
    results = [e.text for e in await agents.entries(record.agent_id) if e.kind == "tool_result"]
    assert any("Noted; continue on your default: blue" in text for text in results)
    await agents.close()
    assert sum(run_.cost_usd or 0.0 for run_ in sink.runs) < BUDGET_USD


@pytest.mark.sdk
async def test_an_agent_reads_a_file_under_the_root_from_the_run_folder(tmp_path: Path):
    _, sink, _, _, build = rig(tmp_path)
    agents = build()
    (tmp_path / "root" / "secret.txt").write_text("The codeword is MARMALADE.")
    record = await agents.start(
        f"Read the file {tmp_path / 'root' / 'secret.txt'} and report its codeword in one word.",
        name="reader",
    )
    await until(lambda: record.status in ("idle", "failed"))
    assert record.status == "idle", record.error
    assert "marmalade" in (record.report or "").lower()
    assert (tmp_path / "data" / "run" / "agents").is_dir()
    await agents.close()
    spent = sum(run_.cost_usd or 0.0 for run_ in sink.runs)
    print(f"agent read test cost_usd={spent:.4f}")
    assert 0 < spent < 0.10
