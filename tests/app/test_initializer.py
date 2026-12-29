import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from huggingface_hub import constants

from jarvis.app.initializer import Initializer
from jarvis.app.model_fetcher import ModelFetcher
from jarvis.config import JarvisConfig
from jarvis.memory.embedder import Embedder
from jarvis.skills.skills import BUNDLED_PLUGIN
from tests.rig.computer import computer


@pytest.fixture
def rig(config: JarvisConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path / "hub"))
    rig = SimpleNamespace(config=config, granted=True)

    class Permissions:
        def check(self) -> dict[str, bool]:
            return {"Accessibility": rig.granted, "Screen Recording": True}

        def automation_apps(self) -> list[str]:
            return ["Mail"]

    embedder = Embedder(config.memory.embed_model, config.paths.models_dir)
    machine = computer(config, permissions=Permissions(), embedder=embedder)
    rig.machine = machine
    rig.initializer = lambda plugin=BUNDLED_PLUGIN: Initializer(
        config, tmp_path / "CLAUDE.md", plugin, machine
    )
    rig.data = config.paths.data_dir
    return rig


def install_models(rig: SimpleNamespace) -> None:
    for weights in ModelFetcher(rig.config, rig.machine).weights:
        if weights.needed:
            weights.folder.mkdir(parents=True)


async def run(initializer: Initializer) -> list[str]:
    return [initializer.claude_md(lambda question: True), *await initializer.run()]


async def test_a_fresh_install_creates_the_folders_and_names_the_next_steps(rig, tmp_path):
    lines = await run(rig.initializer())
    folders = (rig.data, rig.data / "backups", rig.data / "memory", rig.data / "plugin" / "skills")
    assert all(folder.is_dir() for folder in folders)
    manifest = json.loads((rig.data / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "owner"
    assert not list(rig.data.rglob(".git"))
    assert lines[1].startswith("Created ")
    assert any(line.startswith("Models missing: parakeet, embedder, pocket-tts") for line in lines)
    assert any(line.startswith("Bundled plugin present") for line in lines)
    assert lines[-2] == "Init finished."
    assert lines[-1] == "Next: run `uv run jarvis fetch-models`, then `uv run jarvis`."


async def test_a_second_run_changes_nothing_and_says_so(rig, tmp_path):
    install_models(rig)
    await run(rig.initializer())
    before = sorted(path for path in tmp_path.rglob("*"))
    lines = await run(rig.initializer())
    assert sorted(tmp_path.rglob("*")) == before
    assert lines[-2:] == ["Nothing changed.", "Next: run `uv run jarvis`."]
    assert any(line.startswith("Models present: ") for line in lines)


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
