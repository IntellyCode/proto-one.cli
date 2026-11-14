import json
import os

import pytest

from jarvis.app import core_builder
from jarvis.app.app_parts import AppParts
from jarvis.app.core_builder import CoreBuilder
from jarvis.config import JarvisConfig
from jarvis.lexicon.ordinary_words import VOCABULARY
from jarvis.places.file_search import FileSearch
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder

PIECES = ["<unk>", "▁the", "▁um"]


async def opened(config: JarvisConfig, monkeypatch: pytest.MonkeyPatch) -> AppParts:
    """Returns text-mode parts after `CoreBuilder.build` and `open`, on the fake gateway."""
    vocabulary = config.paths.models_dir / VOCABULARY
    vocabulary.parent.mkdir(parents=True)
    vocabulary.write_text(json.dumps({"joint": {"vocabulary": PIECES}}))
    gateway = FakeClaudeGateway()
    gateway.denied = {"personality", "probe", "sleep_light"}
    monkeypatch.setattr(core_builder, "ClaudeGateway", lambda *args, **kwargs: gateway)
    monkeypatch.setattr(core_builder, "Embedder", lambda *args: FakeEmbedder())
    parts = AppParts()
    core = CoreBuilder(config, False)
    core.build(parts)
    await core.open(parts)
    return parts


async def test_open_runs_the_first_round_and_sets_the_parts_built_on_memory(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        phases = {system: status.status for system, status in parts.startup.systems.items()}
        assert phases == {
            "database": "ready",
            "speaker_embedder": "failed",
            "lexicon": "waiting",
            "people": "waiting",
            "embedder": "waiting",
            "mind": "waiting",
            "reflection": "waiting",
            "input": "waiting",
            "heartbeat": "waiting",
        }
        assert parts.resume is None
        assert parts.speaker_embedder is None
        assert (parts.tasks, parts.dropping, parts.seeding) == ([], set(), None)
        assert parts.gateway.usage is None
    finally:
        await parts.memory.close()


async def test_the_core_builds_one_file_search_over_the_root(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        assert isinstance(parts.file_search, FileSearch)
        assert parts.file_search._root == config.paths.wiki_dir
        assert parts.file_search._top == config.heartbeat.find_files_top
        assert parts.file_search._list_top == config.heartbeat.list_folder_top
        assert parts.file_search._recent_days == config.heartbeat.recent_days
        assert parts.file_search._leave_out == [os.path.realpath(config.paths.data_dir)]
    finally:
        await parts.memory.close()


async def test_the_wiki_list_searches_through_the_file_search(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        assert parts.wikis._search is parts.file_search
    finally:
        await parts.memory.close()


async def test_the_reader_follows_the_wiki_list(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    parts = await opened(config, monkeypatch)
    try:
        page = config.paths.wiki_dir / "notes" / "wiki" / "concepts" / "attention.md"
        page.parent.mkdir(parents=True)
        page.write_text("# Attention\n")
        parts.wikis._wikis = ["notes"]
        assert parts.reader.pages() == ["notes/wiki/concepts/attention.md"]
    finally:
        await parts.memory.close()
