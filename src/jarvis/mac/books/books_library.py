import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

from jarvis.mac.books.book_record import BookRecord

LIBRARY_DIR = (
    Path.home()
    / "Library"
    / "Containers"
    / "com.apple.iBooksX"
    / "Data"
    / "Documents"
    / "BKLibrary"
)
LIBRARY_FILE = "BKLibrary-*.sqlite"
WAIT_S = 2.0
BUSY = "Books is busy; ask again in a moment ({error})."
MISSING = "Books keeps no {name} database on this Mac."
KINDS = {1: "epub", 3: "pdf", 5: "audiobook"}
SERIES = "com.apple.ibooks.BKLibraryDataSourceSeries"
SNAPSHOT = ("", "-wal", "-shm")
EVERY_BOOK = "All_Collection_ID"
SELECT = """
SELECT a.ZASSETID, a.ZTITLE, a.ZAUTHOR, a.ZCONTENTTYPE, a.ZPATH, a.ZREADINGPROGRESS,
       a.ZISFINISHED, a.ZSTOREID,
       (SELECT group_concat(c.ZTITLE, '|') FROM ZBKCOLLECTIONMEMBER m
        JOIN ZBKCOLLECTION c ON c.Z_PK = m.ZCOLLECTION
        WHERE m.ZASSET = a.Z_PK AND IFNULL(c.ZDELETEDFLAG, 0) = 0
          AND c.ZCOLLECTIONID != :every) AS collections
FROM ZBKLIBRARYASSET a
WHERE IFNULL(a.ZDATASOURCEIDENTIFIER, '') != :series AND IFNULL(a.ZISHIDDEN, 0) = 0 {where}
ORDER BY a.ZLASTOPENDATE DESC
"""


class BooksLibrary:
    """Reads the owner's Apple Books catalogue from the BKLibrary database in `directory`.

    `search(query, collection, limit)` returns up to `limit` books whose title, author or
    collection holds `query` and whose collections hold `collection`, case aside, the most
    recently opened first; `book(asset_id)` returns one book or None; `database()` returns the
    database's path. Series entries and hidden
    books stay out. Each read takes a snapshot of the database with its write-ahead log, so the
    answer matches what Books shows.
    """

    def __init__(self, directory: Path):
        self._directory = directory

    def database(self) -> Path:
        """Returns the path of the BKLibrary database."""
        return database(self._directory, LIBRARY_FILE)

    def search(self, query: str, collection: str, limit: int) -> list[BookRecord]:
        """Returns up to `limit` books holding `query` within `collection`."""
        rows = query_rows(self._directory, LIBRARY_FILE, SELECT.format(where=""), _params())
        needle, shelf = query.casefold(), collection.casefold()
        found = []
        for row in rows:
            record = _record(row)
            shelves = " ".join(record.collections).casefold()
            words = f"{record.title} {record.author} {shelves}".casefold()
            if needle in words and shelf in shelves:
                found.append(record)
        return found[:limit]

    def book(self, asset_id: str) -> BookRecord | None:
        """Returns the book with `asset_id`, or None."""
        rows = query_rows(
            self._directory,
            LIBRARY_FILE,
            SELECT.format(where="AND a.ZASSETID = :asset"),
            {**_params(), "asset": asset_id},
        )
        return _record(rows[0]) if rows else None


def database(directory: Path, pattern: str) -> Path:
    """Returns the database file in `directory` matching `pattern`, the last by name.

    A folder without one raises `RuntimeError`.
    """
    paths = sorted(directory.glob(pattern))
    if not paths:
        raise RuntimeError(MISSING.format(name=pattern.split("*")[0].strip("-_")))
    return paths[-1]


def query_rows(
    directory: Path, pattern: str, sql: str, params: dict[str, Any]
) -> list[sqlite3.Row]:
    """Returns the rows of `sql` on a snapshot of the database in `directory` matching `pattern`.

    The database file and its write-ahead log and shared memory, when present, are copied into a
    temporary folder, read there and deleted, so Books' folder stays as Books left it. An
    unreadable or locked copy raises `RuntimeError` with the busy line.
    """
    source = database(directory, pattern)
    with tempfile.TemporaryDirectory() as folder:
        for suffix in SNAPSHOT:
            original = source.with_name(source.name + suffix)
            if original.exists():
                shutil.copyfile(original, Path(folder) / original.name)
        try:
            with closing(sqlite3.connect(Path(folder) / source.name, timeout=WAIT_S)) as db:
                db.row_factory = sqlite3.Row
                return db.execute(sql, params).fetchall()
        except sqlite3.DatabaseError as error:
            raise RuntimeError(BUSY.format(error=error)) from error


def _params() -> dict[str, Any]:
    """Returns the fixed parameters of the catalogue query."""
    return {"every": EVERY_BOOK, "series": SERIES}


def _record(row: sqlite3.Row) -> BookRecord:
    """Returns the `BookRecord` of one catalogue row."""
    return BookRecord(
        asset_id=row["ZASSETID"],
        title=row["ZTITLE"] or "",
        author=row["ZAUTHOR"] or "",
        kind=KINDS.get(row["ZCONTENTTYPE"], "other"),
        path=row["ZPATH"] or "",
        collections=(row["collections"] or "").split("|") if row["collections"] else [],
        progress=row["ZREADINGPROGRESS"] or 0.0,
        finished=bool(row["ZISFINISHED"]),
        store_bought=bool(row["ZSTOREID"]),
    )
