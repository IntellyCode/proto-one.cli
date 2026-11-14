import asyncio
import json
from pathlib import Path

import pytest
from loguru import logger

from jarvis.contracts import FileEntry, FoundFiles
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


class FakeSearch:
    """A file search whose `folders_named` returns scripted folder entries."""

    def __init__(self, markers: list[Path]):
        self.markers = markers
        self.names: list[str] | None = None

    async def folders_named(self, names: list[str]) -> FoundFiles:
        """Returns the scripted marker folders and records the names asked for."""
        self.names = names
        entries = [
            FileEntry(path=str(path), kind="folder", size=None, modified=0.0)
            for path in self.markers
        ]
        return FoundFiles(entries=entries, total=len(entries), status="complete")


def wiki_marker(root: Path, relative: str, name: str = "concepts") -> Path:
    path = root / relative / "wiki" / name
    path.mkdir(parents=True)
    return path


def make_list(
    root: Path,
    kv: FakeKv,
    remembered: list[tuple[str, str]],
    clock: Clock,
    sleep: Sleeping,
    *markers: Path,
) -> WikiList:
    async def remember(path: str, what: str) -> str:
        remembered.append((path, what))
        return f"Remembered {path}."

    return WikiList(root, FakeSearch(list(markers)), kv, remember, clock, sleep)


async def test_find_returns_wikis_at_any_depth(tmp_path: Path):
    markers = [wiki_marker(tmp_path, "A"), wiki_marker(tmp_path, "x/y/z/B", "sources")]
    assert await WikiList(tmp_path, FakeSearch(markers), FakeKv(), None).find() == [
        "A",
        "x/y/z/B",
    ]


async def test_a_wiki_inside_a_wiki_belongs_to_the_outer_one(tmp_path: Path):
    markers = [wiki_marker(tmp_path, "A"), wiki_marker(tmp_path, "A/nested/B")]
    assert await WikiList(tmp_path, FakeSearch(markers), FakeKv(), None).find() == ["A"]


async def test_a_root_that_is_a_wiki_holds_its_nested_wikis(tmp_path: Path):
    markers = [wiki_marker(tmp_path, ""), wiki_marker(tmp_path, "x/B")]
    assert await WikiList(tmp_path, FakeSearch(markers), FakeKv(), None).find() == [""]


async def test_a_wiki_reported_twice_is_kept_once(tmp_path: Path):
    marker = wiki_marker(tmp_path, "actual")
    assert await WikiList(tmp_path, FakeSearch([marker, marker]), FakeKv(), None).find() == [
        "actual"
    ]


async def test_a_concepts_folder_outside_a_wiki_folder_is_passed_over(tmp_path: Path):
    outside = tmp_path / "notes" / "concepts"
    outside.mkdir(parents=True)
    assert await WikiList(tmp_path, FakeSearch([outside]), FakeKv(), None).find() == []


async def test_find_asks_for_the_layout_names(tmp_path: Path):
    search = FakeSearch([])
    await WikiList(tmp_path, search, FakeKv(), None).find()
    assert search.names == ["concepts", "sources"]


async def test_refresh_stores_the_list_and_remembers_each_new_wiki(tmp_path: Path):
    kv = FakeKv()
    remembered = []
    wiki_list = make_list(
        tmp_path,
        kv,
        remembered,
        Clock(1000.0),
        Sleeping(),
        wiki_marker(tmp_path, "A"),
        wiki_marker(tmp_path, "B"),
    )
    await wiki_list.refresh_if_due()
    assert json.loads(kv.values[KEY]) == {"ts": 1000.0, "wikis": ["A", "B"]}
    assert remembered == [
        (str(tmp_path / "A"), PLACE_LINE),
        (str(tmp_path / "B"), PLACE_LINE),
    ]
    assert wiki_list.current() == ["A", "B"]


async def test_a_fresh_stored_list_is_used_without_a_search(tmp_path: Path, monkeypatch):
    kv = FakeKv({KEY: json.dumps({"ts": 990.0, "wikis": ["Stored"]})})
    wiki_list = make_list(tmp_path, kv, [], Clock(1000.0), Sleeping())

    async def fail():
        raise AssertionError("the search ran")

    monkeypatch.setattr(wiki_list, "find", fail)
    with pytest.raises(asyncio.CancelledError):
        await wiki_list.run()
    assert wiki_list.current() == ["Stored"]


async def test_a_failing_refresh_is_logged_and_the_list_keeps_running(tmp_path: Path):
    logs: list[str] = []
    sink = logger.add(logs.append, level="ERROR", format="{message}")
    sleeping = Sleeping()

    async def remember(path: str, what: str) -> str:
        raise RuntimeError("embedder down")

    wiki_list = WikiList(
        tmp_path,
        FakeSearch([wiki_marker(tmp_path, "A")]),
        FakeKv(),
        remember,
        Clock(1000.0),
        sleeping,
    )
    try:
        with pytest.raises(asyncio.CancelledError):
            await wiki_list.run()
    finally:
        logger.remove(sink)
    assert any("Wiki refresh under" in line for line in logs)
    assert sleeping.calls == 2


async def test_a_stale_stored_list_is_searched_again(tmp_path: Path):
    kv = FakeKv({KEY: json.dumps({"ts": 1000.0 - REFRESH_S, "wikis": ["Old"]})})
    remembered = []
    wiki_list = make_list(
        tmp_path, kv, remembered, Clock(1000.0), Sleeping(), wiki_marker(tmp_path, "A")
    )
    await wiki_list.refresh_if_due()
    assert wiki_list.current() == ["A"]
    assert json.loads(kv.values[KEY]) == {"ts": 1000.0, "wikis": ["A"]}
    assert remembered == [(str(tmp_path / "A"), PLACE_LINE)]
