import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.agents.agent_folders import AgentFolders
from jarvis.agents.agent_history import BEGIN, AgentHistory
from jarvis.agents.agent_prompt import AgentPrompt
from jarvis.agents.agent_store import AgentStore
from jarvis.agents.escalate_tool import EscalateTool
from jarvis.agents.process_rss import ProcessRss
from jarvis.contracts import AgentQuestion, AgentRecord
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.skills.skills import Skills
from tests.agents.conftest import PROMPTS, standing
from tests.fakes.owner import owner
from tests.fakes.served import served


def record(**fields) -> AgentRecord:
    return AgentRecord(
        agent_id="a" * 32,
        name="tea",
        task="Research tea",
        model="sonnet",
        effort="medium",
        status="idle",
        started_ts=1.0,
        **fields,
    )


def test_the_store_round_trips_records_with_questions(tmp_path):
    store = AgentStore(tmp_path / "agents" / "agents.json")
    assert store.load() == []
    question = AgentQuestion(
        question_id="q1", ts=2.0, question="Which?", blocking=True, default="a"
    )
    saved = record(report="Done.", questions=[question], session_id="s-1")
    store.save([saved])
    assert store.load() == [saved]
    assert json.loads((tmp_path / "agents" / "agents.json").read_text())[0]["name"] == "tea"


async def test_the_escalate_tool_calls_ask_and_replies_with_its_text():
    calls = []

    async def ask(agent_id, question, blocking, default):
        calls.append((agent_id, question, blocking, default))
        return "Noted"

    [definition] = served([EscalateTool("a1", ask).definition])
    assert definition.name == "escalate"
    reply = await definition.handler({"question": "Q?", "blocking": False, "default": "d"})
    assert reply["content"][0]["text"] == "Noted"
    assert calls == [("a1", "Q?", False, "d")]


def test_the_prompt_lists_the_owners_skills(tmp_path):
    root = tmp_path / "plugin"
    skill = root / "skills" / "tea" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: tea\ndescription: Brew tea.\n---\nBody\n")
    prompt = AgentPrompt(
        PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis"),
        Skills(tmp_path / "absent", root),
        standing(tmp_path),
        tmp_path / "agents",
        [],
    )
    path = prompt.file(record())
    assert path == tmp_path / "agents" / "aaaaaaaa.md"
    text = path.read_text()
    assert "- plugin:tea: Brew tea." in text
    assert text.index("## Standing preferences") < text.index("## Your skills")
    assert text.index("## Your skills") < text.index("## Your brief")


def test_the_agent_prompt_holds_the_whole_memory_file(tmp_path):
    prompt = AgentPrompt(
        PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis"),
        Skills(tmp_path / "absent", None),
        standing(tmp_path),
        tmp_path / "agents",
        [],
    )
    text = prompt.file(record()).read_text()
    assert "## Recent\n- Yesterday." in text and "## Mistakes" in text


def test_a_memory_without_sections_adds_none(tmp_path):
    prompt = AgentPrompt(
        PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis"),
        Skills(tmp_path / "absent", None),
        standing(tmp_path, ""),
        tmp_path / "agents",
        [],
    )
    assert "## Facts" not in prompt.file(record()).read_text()


async def test_history_rebuilds_entries_with_senders(monkeypatch, tmp_path):
    def message(kind, content):
        return SimpleNamespace(type=kind, message={"content": content})

    messages = [
        message("user", BEGIN),
        message(
            "assistant",
            [
                {"type": "text", "text": "Looking."},
                {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "x"}},
            ],
        ),
        message("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "text"}]),
        message("user", "[Alex] also Y"),
        message("user", "[Jarvis] hurry"),
        message("user", [{"type": "text", "text": "[Request interrupted by user for tool use]"}]),
        message("user", "[Request interrupted by user]"),
        message("assistant", [{"type": "text", "text": "Done."}]),
    ]
    seen = []
    monkeypatch.setattr(
        "jarvis.agents.agent_history.get_session_messages",
        lambda session_id, directory: seen.append((session_id, directory)) or messages,
    )
    history = AgentHistory(owner(), "Jarvis", AgentFolders(tmp_path, tmp_path / "old"))
    entries = await history.entries("s-1", 5.0)
    assert seen == [("s-1", str(tmp_path))]
    assert [(e.kind, e.tool, e.sender) for e in entries] == [
        ("text", None, None),
        ("tool_call", "Read", None),
        ("tool_result", "Read", None),
        ("message", None, "owner"),
        ("message", None, "jarvis"),
        ("interrupted", None, None),
        ("interrupted", None, None),
        ("text", None, None),
    ]
    assert entries[2].text == "text" and entries[3].text == "also Y" and entries[0].ts == 5.0


async def test_process_rss_lists_a_child_process():
    import asyncio

    child = await asyncio.create_subprocess_exec("sleep", "5")
    try:
        sizes = await ProcessRss().children()
        assert child.pid in sizes and sizes[child.pid] > 0
    finally:
        child.kill()
        await child.wait()


def test_the_sender_tag_reads_the_assistants_configured_name(tmp_path):
    history = AgentHistory(owner(), "Friday", AgentFolders(tmp_path, tmp_path / "old"))
    assert history.tagged("jarvis", "hi") == "[Friday] hi"
    assert history.tagged("owner", "hi") == "[Alex] hi"


@pytest.mark.parametrize(
    ("roots", "line"),
    [([Path("/data/work")], "- /data/work"), ([], "Your session has no write folders.")],
)
def test_the_prompt_names_the_write_folders_or_that_there_are_none(tmp_path, roots, line):
    prompt = AgentPrompt(
        PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis"),
        Skills(tmp_path / "absent", None),
        standing(tmp_path),
        tmp_path / "agents",
        roots,
    )
    text = prompt.file(record()).read_text()
    assert line in text
    assert text.index("## Where you write") < text.index("## Your brief")
