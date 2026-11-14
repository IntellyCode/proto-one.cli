from pathlib import Path
from typing import Any

from jarvis.contracts import FileEntry, FoundFiles
from jarvis.places.file_search import LIST_GUARD
from jarvis.places.file_search_tools import FIND_FILES_SCHEMA, FileSearchTools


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


async def test_find_files_passes_the_words_the_folder_and_the_readable_folders():
    search = Search()
    tools = FileSearchTools(search, [Path("/r/a")])
    await handler(tools, "find_files")({"words": "urns", "folder": "/r/a/b"})
    assert search.calls == [("urns", Path("/r/a/b"), [Path("/r/a")])]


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


async def test_an_empty_search_says_it_found_nothing():
    tools = FileSearchTools(Search())
    result = await handler(tools, "find_files")({"words": "urns"})
    assert text(result) == "The search for 'urns' found nothing."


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


async def test_a_search_past_its_time_with_no_hits_keeps_one_line():
    found = FoundFiles(entries=[], total=0, status="timed_out")
    tools = FileSearchTools(Search(found=found))
    lines = text(await handler(tools, "find_files")({"words": "urns"})).splitlines()
    assert lines == [
        "The search for 'urns' ran past its time of 10 s; more precise words or a folder "
        "finish in time."
    ]


async def test_a_guarded_search_opens_with_at_least():
    found = FoundFiles(
        entries=[entry("/r/a/x.md")],
        total=5000,
        status="guarded",
    )
    tools = FileSearchTools(Search(found=found))
    lines = text(await handler(tools, "find_files")({"words": "urns"})).splitlines()
    assert lines[0] == "At least 5000 match 'urns'; the first 1:"
    assert lines[-1] == "More precise words or a folder reach the rest."


async def test_find_files_with_no_words_returns_the_recent_files():
    found = FoundFiles(entries=[entry("/r/a/x.md")], total=3, status="complete")
    search = Search(found=found)
    tools = FileSearchTools(search, [Path("/r/a")])
    lines = text(await handler(tools, "find_files")({})).splitlines()
    assert search.recent_calls == [(None, [Path("/r/a")])]
    assert "opened in the last days" in lines[0]


async def test_blank_words_count_as_none():
    search = Search()
    tools = FileSearchTools(search)
    await handler(tools, "find_files")({"words": "  "})
    assert search.calls == []
    assert len(search.recent_calls) == 1


async def test_a_recent_line_shows_the_opened_date():
    found = FoundFiles(
        entries=[entry("/r/a/x.md", opened=1_763_000_000.0)], total=1, status="complete"
    )
    tools = FileSearchTools(Search(found=found))
    lines = text(await handler(tools, "find_files")({})).splitlines()
    assert "opened " in lines[1]


def test_find_files_needs_no_words():
    assert FIND_FILES_SCHEMA["required"] == []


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


async def test_a_guarded_listing_names_the_guard():
    listed = FoundFiles(
        entries=[entry("/r/a/a.md")],
        total=2,
        status="guarded",
    )
    tools = FileSearchTools(Search(listed=listed))
    lines = text(await handler(tools, "list_folder")({"folder": "/r/a"})).splitlines()
    assert lines[0] == (
        f"/r/a holds more than {LIST_GUARD} entries; the newest 1 of the first 2 read:"
    )


async def test_list_folder_reports_a_file_given_as_folder():
    tools = FileSearchTools(Search(error=NotADirectoryError(20, "Not a directory")))
    result = await handler(tools, "list_folder")({"folder": "/r/a.md"})
    assert "opens as no folder: Not a directory" in text(result)


async def test_both_tools_are_read_only():
    tools = FileSearchTools(Search())
    assert [item.annotations.read_only_hint for item in tools.tools] == [True, True]
