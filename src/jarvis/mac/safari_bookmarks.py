import plistlib
from pathlib import Path

from jarvis.mac.access_error import AccessError

BOOKMARKS = Path.home() / "Library" / "Safari" / "Bookmarks.plist"
READING_LIST = "com.apple.ReadingList"
FULL_DISK_ACCESS = (
    "Safari's bookmarks open to Jarvis once the owner gives Full Disk Access to the terminal app "
    "that runs Jarvis, in System Settings, Privacy & Security, Full Disk Access."
)


class SafariBookmarks:
    """Reads Safari's bookmarks and reading list from its `Bookmarks.plist` at `path`.

    `search(query, limit)` returns up to `limit` bookmarks as `(folder, title, url)` whose
    folder, title or URL holds `query`, case aside, in the order Safari keeps them; the reading
    list is the folder `Reading List`. A file the process may read only with Full Disk Access
    raises `AccessError` naming that grant.
    """

    def __init__(self, path: Path):
        self._path = path

    def search(self, query: str, limit: int) -> list[tuple[str, str, str]]:
        """Returns up to `limit` bookmarks holding `query` as `(folder, title, url)`."""
        try:
            with self._path.open("rb") as file:
                root = plistlib.load(file)
        except PermissionError as error:
            raise AccessError(FULL_DISK_ACCESS) from error
        needle = query.lower()
        found = [
            entry
            for entry in _walk(root, "")
            if needle in " ".join(entry).lower()
        ]
        return found[:limit]


def _walk(node: dict, folder: str) -> list[tuple[str, str, str]]:
    """Returns the bookmarks under `node` as `(folder, title, url)`, depth first."""
    if "URLString" in node:
        title = node.get("URIDictionary", {}).get("title", "")
        return [(folder, title, node["URLString"])]
    title = node.get("Title", "")
    name = "Reading List" if title == READING_LIST else title
    path = "/".join(part for part in (folder, name) if part)
    return [entry for child in node.get("Children", []) for entry in _walk(child, path)]
