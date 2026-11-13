import asyncio
import json
from pathlib import Path

import pytest
from loguru import logger

from jarvis.heartbeat.folder_walk import FolderWalk
from jarvis.heartbeat.wiki_list import KEY, PLACE_LINE, REFRESH_S, WikiList


class FakeKv:
    """A dict-backed kv store with async `get` and `set`."""

    def __init__(self, values: dict[str, str] | None = None):
        self.values = dict(values or {})

    async def get(self, key: str) -> str | None:
        """Returns the value stored under `key`."""
        return self.values.get(key)

    async def set(self, key: str, value: str):
        """Stores `value` under `key`."""
        self.values[key] = value


class Clock:
    """A clock that returns a fixed time."""

    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        """Returns the current time."""
        return self.now


class Sleeping:
    """A sleep that raises CancelledError on its second call."""

    def __init__(self):
        self.calls = 0

    async def __call__(self, seconds: float):
        """Counts the call and raises CancelledError on the second one."""
        self.calls += 1
        if self.calls >= 2:
            raise asyncio.CancelledError


def make_wiki(root: Path, relative: str):
    (root / relative / "wiki" / "concepts").mkdir(parents=True)


def make_list(
    root: Path,
    kv: FakeKv,
    remembered: list[tuple[str, str]],
    clock: Clock,
    sleep: Sleeping,
) -> WikiList:
    async def remember(path: str, what: str) -> str:
        remembered.append((path, what))
        return f"Remembered {path}."

    return WikiList(root, FolderWalk(6), kv, remember, clock, sleep)


def test_find_returns_wikis_at_any_depth(tmp_path: Path):
    make_wiki(tmp_path, "A")
    make_wiki(tmp_path, "x/y/z/B")
    (tmp_path / "C" / "wiki").mkdir(parents=True)
    (tmp_path / "C" / "wiki" / "log.md").write_text("# log\n")
    assert WikiList(tmp_path, FolderWalk(6), FakeKv(), None).find() == ["A", "x/y/z/B"]


def test_a_wiki_inside_a_wiki_belongs_to_the_outer_one(tmp_path: Path):
    make_wiki(tmp_path, "A")
    make_wiki(tmp_path, "A/nested/B")
    assert WikiList(tmp_path, FolderWalk(6), FakeKv(), None).find() == ["A"]


def test_a_root_that_is_a_wiki_holds_its_nested_wikis(tmp_path: Path):
    make_wiki(tmp_path, "")
    make_wiki(tmp_path, "x/B")
    assert WikiList(tmp_path, FolderWalk(6), FakeKv(), None).find() == [""]


def test_a_wiki_behind_a_symlink_is_found_once(tmp_path: Path):
    make_wiki(tmp_path, "actual")
    (tmp_path / "link_a").symlink_to(tmp_path / "actual")
    (tmp_path / "link_b").symlink_to(tmp_path / "actual")
    assert WikiList(tmp_path, FolderWalk(6), FakeKv(), None).find() == ["actual"]


async def test_refresh_stores_the_list_and_remembers_each_new_wiki(tmp_path: Path):
    make_wiki(tmp_path, "A")
    make_wiki(tmp_path, "B")
    kv = FakeKv()
    remembered = []
    wiki_list = make_list(tmp_path, kv, remembered, Clock(1000.0), Sleeping())
    await wiki_list.refresh_if_due()
    assert json.loads(kv.values[KEY]) == {"ts": 1000.0, "wikis": ["A", "B"]}
    assert remembered == [
        (str(tmp_path / "A"), PLACE_LINE),
        (str(tmp_path / "B"), PLACE_LINE),
    ]
    assert wiki_list.current() == ["A", "B"]


async def test_a_fresh_stored_list_is_used_without_a_walk(tmp_path: Path, monkeypatch):
    kv = FakeKv({KEY: json.dumps({"ts": 990.0, "wikis": ["Stored"]})})
    wiki_list = make_list(tmp_path, kv, [], Clock(1000.0), Sleeping())

    def fail():
        raise AssertionError("the walk ran")

    monkeypatch.setattr(wiki_list, "find", fail)
    with pytest.raises(asyncio.CancelledError):
        await wiki_list.run()
    assert wiki_list.current() == ["Stored"]


async def test_a_failing_refresh_is_logged_and_the_list_keeps_running(tmp_path: Path):
    make_wiki(tmp_path, "A")
    logs: list[str] = []
    sink = logger.add(logs.append, level="ERROR", format="{message}")
    sleeping = Sleeping()

    async def remember(path: str, what: str) -> str:
        raise RuntimeError("embedder down")

    wiki_list = WikiList(tmp_path, FolderWalk(6), FakeKv(), remember, Clock(1000.0), sleeping)
    try:
        with pytest.raises(asyncio.CancelledError):
            await wiki_list.run()
    finally:
        logger.remove(sink)
    assert any("Wiki refresh under" in line for line in logs)
    assert sleeping.calls == 2


async def test_a_stale_stored_list_is_walked_again(tmp_path: Path):
    make_wiki(tmp_path, "A")
    kv = FakeKv({KEY: json.dumps({"ts": 1000.0 - REFRESH_S, "wikis": ["Old"]})})
    remembered = []
    wiki_list = make_list(tmp_path, kv, remembered, Clock(1000.0), Sleeping())
    await wiki_list.refresh_if_due()
    assert wiki_list.current() == ["A"]
    assert json.loads(kv.values[KEY]) == {"ts": 1000.0, "wikis": ["A"]}
    assert remembered == [(str(tmp_path / "A"), PLACE_LINE)]
