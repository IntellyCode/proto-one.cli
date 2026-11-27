import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.app import model_fetcher
from jarvis.app.initializer import Initializer
from jarvis.config import JarvisConfig
from jarvis.skills.skills import BUNDLED_PLUGIN
from tests.app.conftest import ROOT

PRESET = ROOT / "config" / "presets" / "jarvis.md"
MEMORY = "# Memory\n"


@pytest.fixture
def rig(config: JarvisConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(model_fetcher.constants, "HF_HUB_CACHE", str(tmp_path / "hub"))
    rig = SimpleNamespace(config=config, seeds=0, seed_result=True, granted=True)

    class Permissions:
        def check(self) -> dict[str, bool]:
            return {"Accessibility": rig.granted, "Screen Recording": True}

        def automation_apps(self) -> list[str]:
            return ["Mail"]

    async def seed() -> bool:
        rig.seeds += 1
        if rig.seed_result:
            memory = config.paths.data_dir / "memory" / "MEMORY.md"
            memory.parent.mkdir(parents=True, exist_ok=True)
            memory.write_text(MEMORY)
        return rig.seed_result

    rig.initializer = lambda plugin=BUNDLED_PLUGIN: Initializer(
        config, tmp_path / "CLAUDE.md", PRESET, plugin, Permissions(), seed
    )
    rig.data = config.paths.data_dir
    return rig


def install_models(config: JarvisConfig, tmp_path: Path) -> None:
    models = config.paths.models_dir
    for name in ("parakeet", "embedder", "pocket-tts"):
        path, _ = model_fetcher.ModelFetcher(config)._target(name)
        path.mkdir(parents=True)
    assert models.is_dir()


def earlier_install(rig: SimpleNamespace, migrated_database: Path, owner: str | None) -> None:
    rig.data.mkdir(parents=True, exist_ok=True)
    shutil.copy(migrated_database, rig.data / "jarvis.db")
    if owner is not None:
        with sqlite3.connect(rig.data / "jarvis.db") as connection:
            connection.execute(
                "INSERT OR REPLACE INTO persons (person_id, name, created_ts) "
                "VALUES ('owner', ?, 1.0)",
                (owner,),
            )
    (rig.data / "memory").mkdir()


async def run(initializer: Initializer) -> list[str]:
    return [initializer.claude_md(lambda question: True), *await initializer.run()]


async def test_a_fresh_install_creates_the_folders_and_names_the_next_steps(rig, tmp_path):
    lines = await run(rig.initializer())
    folders = (rig.data, rig.data / "backups", rig.data / "memory", rig.data / "plugin" / "skills")
    assert all(folder.is_dir() for folder in folders)
    manifest = json.loads((rig.data / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "owner"
    assert not list(rig.data.rglob(".git"))
    assert not (rig.data / "jarvis.db").exists()
    assert (rig.config.paths.config_dir / "personality" / "core.md").is_file()
    assert rig.seeds == 0
    assert lines[1].startswith("Created ")
    assert "No earlier database; nothing to back up" in lines
    assert "No stored name; tell Jarvis your name and he keeps it" in lines
    assert any(line.startswith("Models missing: parakeet, embedder, pocket-tts") for line in lines)
    assert any(line.startswith("Bundled plugin present") for line in lines)
    assert lines[-2] == "Init finished."
    assert lines[-1] == "Next: run `uv run jarvis fetch-models`, then `uv run jarvis`."


async def test_an_upgrade_backs_up_keeps_the_name_and_seeds_the_missing_memory(
    rig, migrated_database
):
    earlier_install(rig, migrated_database, "Denis")
    (rig.data / "memory" / "skills.json").write_text("[]")
    lines = await run(rig.initializer())
    [backup] = (rig.data / "backups").glob("pre-lean-*")
    assert f"Backed up the database and memory files to {backup}" in lines
    assert (backup / "memory" / "skills.json").read_text() == "[]"
    with sqlite3.connect(backup / "jarvis.db") as connection:
        owner = connection.execute("SELECT name FROM persons WHERE person_id = 'owner'")
        assert owner.fetchone() == ("Denis",)
    assert "The database keeps the owner's name, Denis" in lines
    assert rig.seeds == 1
    assert (rig.data / "memory" / "MEMORY.md").read_text() == MEMORY
    assert any("from the old memories" in line for line in lines)


async def test_an_upgrade_with_a_memory_file_leaves_it_untouched(rig, migrated_database):
    earlier_install(rig, migrated_database, None)
    (rig.data / "memory" / "MEMORY.md").write_text("mine\n")
    lines = await run(rig.initializer())
    assert rig.seeds == 0
    assert (rig.data / "memory" / "MEMORY.md").read_text() == "mine\n"
    assert any("present; left as it is" in line for line in lines)
    assert "The database holds no owner's name; Jarvis asks for it at the first start" in lines
    [backup] = (rig.data / "backups").glob("pre-lean-*")
    assert (backup / "memory" / "MEMORY.md").read_text() == "mine\n"


async def test_a_failed_seed_names_the_command_and_leaves_the_memory_absent(rig, migrated_database):
    earlier_install(rig, migrated_database, "Denis")
    rig.seed_result = False
    lines = await run(rig.initializer())
    assert any("memory seed failed; run `uv run jarvis memory-seed`" in line for line in lines)
    assert not (rig.data / "memory" / "MEMORY.md").exists()


async def test_a_second_run_changes_nothing_and_says_so(rig, migrated_database, tmp_path):
    earlier_install(rig, migrated_database, "Denis")
    install_models(rig.config, tmp_path)
    await run(rig.initializer())
    before = sorted(path for path in tmp_path.rglob("*"))
    core = rig.config.paths.config_dir / "personality" / "core.md"
    stamp = core.stat().st_mtime_ns
    lines = await run(rig.initializer())
    assert sorted(tmp_path.rglob("*")) == before
    assert core.stat().st_mtime_ns == stamp
    assert rig.seeds == 1
    assert lines[-2:] == ["Nothing changed.", "Next: run `uv run jarvis`."]
    assert any(line.startswith("Backup present at ") for line in lines)
    assert any(line.startswith("Models present: ") for line in lines)


async def test_a_missing_backups_folder_is_created_before_the_backup(rig, migrated_database):
    earlier_install(rig, migrated_database, "Denis")
    assert not (rig.data / "backups").exists()
    await run(rig.initializer())
    assert len(list((rig.data / "backups").glob("pre-lean-*"))) == 1
    assert not list((rig.data / "backups").glob(".*"))


async def test_an_incomplete_bundled_plugin_names_the_missing_files(rig, tmp_path):
    lines = await run(rig.initializer(plugin=tmp_path / "plugin"))
    line = next(line for line in lines if line.startswith("Bundled plugin incomplete"))
    assert "landau-thinking" in line and "plugin.json" in line and "git checkout plugin" in line


async def test_the_permissions_line_lists_what_the_terminal_lacks(rig):
    rig.granted = False
    lines = await run(rig.initializer())
    line = next(line for line in lines if line.startswith("macOS permissions not yet granted"))
    assert "Accessibility" in line and "Screen Recording" not in line
    assert line.endswith("Automation asks at the first use of Mail")


QUESTION = (
    "May I add a short section to {} so your Claude Code sessions know Jarvis can message them?"
)


def test_a_yes_adds_the_section_after_the_question(rig, tmp_path):
    asked = []
    line = rig.initializer().claude_md(lambda question: asked.append(question) or True)
    path = tmp_path / "CLAUDE.md"
    assert asked == [QUESTION.format(path)]
    assert line == f"Added the Jarvis section to {path}"
    assert "## Messages from Jarvis" in path.read_text()


def test_a_no_leaves_the_file_alone_and_says_so(rig, tmp_path):
    line = rig.initializer().claude_md(lambda question: False)
    assert not (tmp_path / "CLAUDE.md").exists()
    assert line == (
        f"Skipped the Jarvis section of {tmp_path / 'CLAUDE.md'}; "
        "`uv run jarvis init --claude-md-section` adds it"
    )


def test_a_run_without_a_terminal_skips_the_section_and_names_the_flag(rig, tmp_path):
    line = rig.initializer().claude_md(None)
    assert not (tmp_path / "CLAUDE.md").exists()
    assert "--claude-md-section" in line


def test_a_present_section_is_reported_without_a_question(rig, tmp_path):
    rig.initializer().claude_md(lambda question: True)

    def refuse(question: str) -> bool:
        raise AssertionError(question)

    line = rig.initializer().claude_md(refuse)
    assert line == f"{tmp_path / 'CLAUDE.md'} already holds the Jarvis section"
