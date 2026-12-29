import plistlib
from pathlib import Path

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.safari.safari_bookmarks import READING_LIST, SafariBookmarks


def bookmark(title: str, url: str) -> dict:
    """Returns one leaf of Safari's bookmark tree."""
    return {"URIDictionary": {"title": title}, "URLString": url}


def write_plist(path: Path):
    """Writes a bookmark tree with a bar folder and a reading list."""
    tree = {
        "Children": [
            {"Title": "BookmarksBar", "Children": [bookmark("arXiv", "https://arxiv.org")]},
            {"Title": READING_LIST, "Children": [bookmark("Ising notes", "https://ising.org")]},
        ]
    }
    with path.open("wb") as file:
        plistlib.dump(tree, file)


def test_search_lists_matching_bookmarks_and_reading_list(tmp_path: Path):
    path = tmp_path / "Bookmarks.plist"
    write_plist(path)
    bookmarks = SafariBookmarks(path)
    assert bookmarks.search("", 10) == [
        ("BookmarksBar", "arXiv", "https://arxiv.org"),
        ("Reading List", "Ising notes", "https://ising.org"),
    ]
    assert bookmarks.search("ISING", 10) == [("Reading List", "Ising notes", "https://ising.org")]


def test_an_unreadable_file_names_full_disk_access(tmp_path: Path):
    path = tmp_path / "Bookmarks.plist"
    write_plist(path)
    path.chmod(0)
    try:
        with pytest.raises(AccessError, match="Full Disk Access"):
            SafariBookmarks(path).search("", 10)
    finally:
        path.chmod(0o600)
