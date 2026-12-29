import re
from pathlib import Path

from jarvis.mac.books.books_library import database, query_rows

ANNOTATION_DIR = (
    Path.home()
    / "Library"
    / "Containers"
    / "com.apple.iBooksX"
    / "Data"
    / "Documents"
    / "AEAnnotation"
)
ANNOTATION_FILE = "AEAnnotation_*_local.sqlite"
EPOCH = 978307200
HIGHLIGHT = 2
SPINE = re.compile(r"epubcfi\(/6/(\d+)")
SELECT = """
SELECT ZANNOTATIONASSETID, ZANNOTATIONLOCATION, ZANNOTATIONCREATIONDATE,
       ZANNOTATIONSELECTEDTEXT, ZANNOTATIONNOTE
FROM ZAEANNOTATION
WHERE ZANNOTATIONTYPE = :highlight AND IFNULL(ZANNOTATIONDELETED, 0) = 0 {where}
ORDER BY {order}
"""
BOOK_ORDER = "ZPLLOCATIONRANGESTART, ZANNOTATIONCREATIONDATE"
NEWEST = "ZANNOTATIONCREATIONDATE DESC"


class BookNotes:
    """Reads the owner's Books highlights and notes from the AEAnnotation database in `directory`.

    `highlights(asset_id, query, limit)` returns up to `limit` highlights as
    `(asset_id, chapter, created_ts, text, note)` whose text or note holds `query`, case aside:
    one book's in reading order when `asset_id` is given, else the library's newest first.
    `chapter` is the EPUB spine index the highlight sits in, None outside an EPUB location;
    `created_ts` is Unix time; `note` is empty without one. `count(asset_id)` returns how many
    highlights the book holds; `database()` returns the database's path.
    """

    def __init__(self, directory: Path):
        self._directory = directory

    def database(self) -> Path:
        """Returns the path of the AEAnnotation database."""
        return database(self._directory, ANNOTATION_FILE)

    def highlights(
        self, asset_id: str, query: str, limit: int
    ) -> list[tuple[str, int | None, float, str, str]]:
        """Returns up to `limit` highlights holding `query`, of one book or of the library."""
        where = "AND ZANNOTATIONASSETID = :asset" if asset_id else ""
        sql = SELECT.format(where=where, order=BOOK_ORDER if asset_id else NEWEST)
        rows = query_rows(
            self._directory, ANNOTATION_FILE, sql, {"highlight": HIGHLIGHT, "asset": asset_id}
        )
        needle = query.casefold()
        found = []
        for row in rows:
            text, note = row["ZANNOTATIONSELECTEDTEXT"] or "", row["ZANNOTATIONNOTE"] or ""
            if needle in f"{text} {note}".casefold():
                found.append(
                    (
                        row["ZANNOTATIONASSETID"],
                        _chapter(row["ZANNOTATIONLOCATION"] or ""),
                        (row["ZANNOTATIONCREATIONDATE"] or 0.0) + EPOCH,
                        text,
                        note,
                    )
                )
        return found[:limit]

    def count(self, asset_id: str) -> int:
        """Returns how many highlights the book `asset_id` holds."""
        return len(self.highlights(asset_id, "", 1_000_000))


def _chapter(location: str) -> int | None:
    """Returns the spine index of an EPUB CFI's first step, or None."""
    match = SPINE.match(location)
    return int(match.group(1)) // 2 - 1 if match else None
