from pathlib import Path
from typing import Any

from jarvis.contracts import FileEntry, FoundFiles
from jarvis.places.file_search_tools import FileSearchTools


class Search:
    """Returns scripted results and records the arguments of each call."""

    def __init__(
        self,
        found: FoundFiles | None = None,
        listed: FoundFiles | None = None,
        error: OSError | None = None,
        inside: bool = True,
    ) -> None:
        self.found = found or FoundFiles(entries=[], total=0, status="complete")
        self.listed = listed or FoundFiles(entries=[], total=0, status="complete")
        self.error = error
        self.held = inside
        self.calls: list[tuple[str, Path | None, list[Path] | None]] = []
        self.recent_calls: list[tuple[Path | None, list[Path] | None]] = []
        self.listed_calls: list[tuple[Path, list[Path] | None]] = []

    async def find(
        self, words: str, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Records the call and returns the scripted result."""
        self.calls.append((words, folder, inside))
        return self.found

    async def recent(
        self, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Records the call and returns the scripted result."""
        self.recent_calls.append((folder, inside))
        return self.found

    async def listing(self, folder: Path, inside: list[Path] | None = None) -> FoundFiles:
        """Records the call and returns the scripted result or raises the scripted error."""
        self.listed_calls.append((folder, inside))
        if self.error is not None:
            raise self.error
        return self.listed

    async def holds(self, path: Path, inside: list[Path] | None = None) -> bool:
        """Returns the scripted rule result."""
        return self.held


def entry(
    path: str,
    kind: str = "file",
    size: int | None = 12,
    modified: float = 0.0,
    opened: float | None = None,
) -> FileEntry:
    return FileEntry(path=path, kind=kind, size=size, modified=modified, opened=opened)


def handler(tools: FileSearchTools, name: str):
    return next(item.handler for item in tools.tools if item.name == name)


def text(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_find_files_reports_the_total_and_the_first_entries():
    found = FoundFiles(
        entries=[entry("/r/a/x.md"), entry("/r/a/y.md")],
        total=1252,
        status="complete",
    )
    tools = FileSearchTools(Search(found=found))
    lines = text(await handler(tools, "find_files")({"words": "urns"})).splitlines()
    assert lines[0] == "1252 match 'urns'; the first 2:"
    assert lines[1].startswith("/r/a/x.md | ")
    assert lines[2].startswith("/r/a/y.md | ")
    assert lines[-1] == "More precise words or a folder reach the rest."


async def test_find_files_names_a_folder_outside_the_rules():
    tools = FileSearchTools(Search(inside=False))
    result = await handler(tools, "find_files")({"words": "urns", "folder": "/x"})
    assert text(result).startswith("/x lies outside the folders you may search")


async def test_a_search_past_its_time_names_the_time_and_the_advice():
    found = FoundFiles(
        entries=[entry("/r/a/x.md")],
        total=1,
        status="timed_out",
    )
    tools = FileSearchTools(Search(found=found))
    lines = text(await handler(tools, "find_files")({"words": "urns"})).splitlines()
    assert lines[0] == (
        "The search for 'urns' ran past its time of 10 s; more precise words or a folder "
        "finish in time."
    )
    assert lines[1] == "What arrived before it:"
    assert lines[2].startswith("/r/a/x.md | ")


async def test_find_files_with_no_words_returns_the_recent_files():
    found = FoundFiles(entries=[entry("/r/a/x.md")], total=3, status="complete")
    search = Search(found=found)
    tools = FileSearchTools(search, [Path("/r/a")])
    lines = text(await handler(tools, "find_files")({})).splitlines()
    assert search.recent_calls == [(None, [Path("/r/a")])]
    assert "opened in the last days" in lines[0]


async def test_list_folder_lists_names_kinds_sizes_and_dates():
    listed = FoundFiles(
        entries=[entry("/r/a/sub", "folder", None), entry("/r/a/a.md")],
        total=2,
        status="complete",
    )
    tools = FileSearchTools(Search(listed=listed))
    lines = text(await handler(tools, "list_folder")({"folder": "/r/a"})).splitlines()
    assert lines[0] == "/r/a holds 2 entries; the newest 2:"
    assert lines[1].startswith("sub/ | folder | ")
    assert lines[2].startswith("a.md | 12 bytes | ")
