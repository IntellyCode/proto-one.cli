import shutil
import sqlite3
from pathlib import Path

import pytest

from jarvis.memory.memory_folder import MemoryFolder
from jarvis.reflector.memory_seed import MemorySeed
from jarvis.reflector.reflector import LAST_TS
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.brain.conftest import REPO_CONFIG
from tests.fakes.owner import owner
from tests.memory.samples import memory_file, turn

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.01, stop_reason="end_turn", is_error=False, result=""
)
OLD = """
CREATE TABLE person_names (person_id TEXT, name TEXT, created_ts REAL);
CREATE TABLE memories (kind TEXT, text TEXT, attrs TEXT, status TEXT, created_ts REAL);
INSERT INTO person_names VALUES ('p-1', 'Alex', 1.0), ('p-2', 'Ben', 2.0);
INSERT INTO memories VALUES ('fact', 'Alex lives in Munich.', '{}', 'active', 1.0);
INSERT INTO memories VALUES ('fact', 'Alex lives in Berlin.', '{}', 'archived', 0.5);
INSERT INTO memories VALUES ('preference', 'Alex wants short replies.', '{}', 'active', 2.0);
INSERT INTO memories VALUES ('gist', 'A long gist text.', '{"title": "Rule 8"}', 'active', 3.0);
"""


@pytest.fixture
def database(tmp_path: Path) -> Path:
    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.executescript(OLD)
    connection.commit()
    connection.close()
    return path


@pytest.fixture
def folder(config) -> MemoryFolder:
    return MemoryFolder(config.paths.data_dir / "memory", config.owner_skills_dir, 6000)


@pytest.fixture
async def seed(config, memory, gateway, prompts, folder, database) -> MemorySeed:
    shutil.copy(REPO_CONFIG / "prompts" / "memory_seed.md", config.paths.config_dir / "prompts")
    await memory.conversations.open("C-1", 1_000.0)
    await memory.turns.append(turn("T-1", "C-1", 1_000.0, "Draft the email.", speaker="user"))
    await memory.turns.append(turn("T-2", "C-1", 1_002.0, "Done.", speaker="assistant"))
    return MemorySeed(
        gateway,
        prompts,
        memory.turns,
        memory.kv,
        folder,
        config.memory_file,
        owner(),
        "Jarvis",
        database,
    )


async def test_the_seed_writes_the_file_from_the_active_old_memories_and_the_turns(
    seed, gateway, folder, memory
):
    gateway.script("memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file()}"), RESULT])
    assert await seed.run() is True
    assert folder.memory() == memory_file()
    message = gateway.sessions[0].prompts[0]
    assert "# The persons\nAlex, Ben" in message
    assert "- Alex lives in Munich." in message and "Berlin" not in message
    assert "# The preferences\n- Alex wants short replies." in message
    assert "# The gist titles\n- Rule 8" in message and "A long gist text" not in message
    assert message.endswith(
        "# The latest turns\nAlex: Draft the email.\nJarvis [reply]: Right, Done."
    )
    assert await memory.kv.get(LAST_TS) == "1002.0"
    [options] = gateway.opens
    assert (options["role"], options["effort"], options["job_id"]) == (
        "memory",
        "medium",
        "reflector-seed",
    )


async def test_a_file_over_the_cap_goes_back_once_to_be_shortened(seed, gateway, folder):
    gateway.script(
        "memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file('- a line\n' * 1_000)}"), RESULT]
    )
    gateway.script("memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file()}"), RESULT])
    assert await seed.run() is True
    assert folder.memory() == memory_file()
    assert gateway.sessions[1].prompts[0].startswith("# Shorten\nThe memory file below holds 9")


async def test_the_seed_leaves_an_existing_file_as_it_is(seed, gateway, folder):
    folder.write({"MEMORY.md": memory_file("- kept\n")}, set())
    assert await seed.run() is False
    assert gateway.opens == []
    assert folder.memory() == memory_file("- kept\n")


async def test_the_seed_runs_without_an_old_database(seed, gateway, tmp_path):
    seed._database = tmp_path / "absent.db"
    gateway.script("memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file()}"), RESULT])
    assert await seed.run() is True
    assert "# The persons" not in gateway.sessions[0].prompts[0]


@pytest.mark.parametrize("reply", ["No file here.", "=== MEMORY.md\n- Alex drinks tea.\n"])
async def test_an_unusable_reply_leaves_the_file_absent(seed, gateway, folder, memory, reply):
    gateway.script("memory", [TextDelta(text=reply), RESULT])
    assert await seed.run() is False
    assert folder.memory() == ""
    assert await memory.kv.get(LAST_TS) is None


async def test_the_seed_reads_kept_turns_alone(seed, gateway, memory):
    await memory.turns.append(
        turn("T-3", "C-1", 1_004.0, "A secret.", speaker="user", off_record=True)
    )
    gateway.script("memory", [TextDelta(text=f"=== MEMORY.md\n{memory_file()}"), RESULT])
    await seed.run()
    assert "secret" not in gateway.sessions[0].prompts[0]
