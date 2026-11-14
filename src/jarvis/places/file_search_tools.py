import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.contracts import FileEntry
from jarvis.places.file_search import LIST_GUARD, SEARCH_S

if TYPE_CHECKING:
    from jarvis.places.file_search import FileSearch

FIND_FILES_SCHEMA = {
    "type": "object",
    "properties": {
        "words": {
            "type": "string",
            "description": (
                "The words to look for, in names and text, for example 'Ellsberg urn'. "
                "Separate alternatives with OR. Leave words out to see what the owner opened "
                "lately."
            ),
        },
        "folder": {
            "type": "string",
            "description": "The absolute path of a folder to search inside.",
        },
    },
    "required": [],
}
LIST_FOLDER_SCHEMA = {
    "type": "object",
    "properties": {
        "folder": {"type": "string", "description": "The absolute path of the folder."}
    },
    "required": ["folder"],
}
READ_ONLY = ToolAnnotations(readOnlyHint=True)


class FileSearchTools:
    """The read-only tools `find_files` and `list_folder` over a `FileSearch`.

    Their results lie inside the folders of `inside` when given. `find_files` replies with the
    total and the search's first entries, `list_folder` with a folder's total and its newest
    entries, one line each with its kind, size and date.
    """

    def __init__(self, search: "FileSearch", inside: list[Path] | None = None) -> None:
        self._search = search
        self._inside = inside
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "find_files",
                "Finds files and folders in your folder by words in their names or text, through "
                "the Mac's own search index. Names holding the words come first, newest first, "
                "then text matches, newest first. With no words it returns the files and folders "
                "the owner opened lately, newest first. The reply gives the total and the first "
                "few with their dates; when the total is large or the search runs out of time, "
                "use more precise words or a folder.",
                FIND_FILES_SCHEMA,
                READ_ONLY,
            )(self._find),
            tool(
                "list_folder",
                "Lists one folder in your folder, newest first: each entry's name, kind, size "
                "and date, and how many entries it holds.",
                LIST_FOLDER_SCHEMA,
                READ_ONLY,
            )(self._list),
        ]

    async def _find(self, args: dict[str, Any]) -> dict[str, Any]:
        words = (args.get("words") or "").strip()
        folder = Path(args["folder"]) if args.get("folder") else None
        if folder is not None and not await self._search.holds(folder, self._inside):
            return _text(
                f"{folder} lies outside the folders you may search; name a folder inside them."
            )
        target = repr(words) if words else "the recent files"
        where = f" in {folder}" if folder is not None else ""
        if words:
            found = await self._search.find(words, folder, self._inside)
        else:
            found = await self._search.recent(folder, self._inside)
        if found.status == "timed_out":
            lines = [
                f"The search for {target}{where} ran past its time of {SEARCH_S:.0f} s; "
                "more precise words or a folder finish in time."
            ]
            if found.entries:
                lines.append("What arrived before it:")
                lines += [_line(entry, entry.path) for entry in found.entries]
            return _text("\n".join(lines))
        if found.total == 0 and found.status == "complete":
            return _text(f"The search for {target}{where} found nothing.")
        match = f"At least {found.total}" if found.status == "guarded" else str(found.total)
        if words:
            lines = [f"{match} match {words!r}{where}; the first {len(found.entries)}:"]
        else:
            lines = [f"{match} opened in the last days{where}; the newest {len(found.entries)}:"]
        lines += [_line(entry, entry.path) for entry in found.entries]
        if found.status == "guarded" or found.total > len(found.entries):
            lines.append("More precise words or a folder reach the rest.")
        return _text("\n".join(lines))

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        folder = Path(args["folder"])
        if not await self._search.holds(folder, self._inside):
            return _text(
                f"{folder} lies outside the folders you may read; name a folder inside them."
            )
        try:
            found = await self._search.listing(folder, self._inside)
        except OSError as error:
            return _text(f"{folder} opens as no folder: {error.strerror}.")
        if found.status == "guarded":
            lines = [
                f"{folder} holds more than {LIST_GUARD} entries; the newest "
                f"{len(found.entries)} of the first {found.total} read:"
            ]
        else:
            lines = [f"{folder} holds {found.total} entries; the newest {len(found.entries)}:"]
        lines += [_line(entry, os.path.basename(entry.path)) for entry in found.entries]
        if found.total > len(found.entries):
            lines.append("find_files with this folder reaches the rest.")
        return _text("\n".join(lines))


def _line(entry: FileEntry, label: str) -> str:
    if entry.opened is None:
        date = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.modified))
    else:
        date = "opened " + time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.opened))
    if entry.kind == "folder":
        return f"{label}/ | folder | {date}"
    return f"{label} | {entry.size} bytes | {date}"


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
