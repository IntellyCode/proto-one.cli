import sqlite3
from pathlib import Path

import pytest

from jarvis.mac.books.books_library import SERIES, BooksLibrary

UBIQUITY = "com.apple.ibooks.datasource.ubiquity"
PURCHASES = "com.apple.ibooks.datasource.jalisco.purchases"
ASSETS = [
    (1, "A1", "Deep Work", "Cal Newport", 1, "/books/Deep.epub", 1, 0.5, 0, None, UBIQUITY, 30),
    (2, "A2", "Plato", "Plato", 3, "/books/Plato.pdf", 3, 0.0, 0, None, UBIQUITY, 20),
    (3, "915", "Romeo and Juliet", "Shakespeare", 1, None, 3, 1.0, 1, "915", PURCHASES, 10),
    (4, "S1", "A Series", "Many", 1, None, 5, 0.0, 0, "77", SERIES, 40),
]


def write_library(directory: Path) -> sqlite3.Connection:
    """Writes a BKLibrary-shaped database in WAL mode and returns its open writer."""
    db = sqlite3.connect(directory / "BKLibrary-1-test.sqlite")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.execute(
        "CREATE TABLE ZBKLIBRARYASSET (Z_PK INTEGER, ZASSETID TEXT, ZTITLE TEXT, ZAUTHOR TEXT, "
        "ZCONTENTTYPE INTEGER, ZPATH TEXT, ZSTATE INTEGER, ZREADINGPROGRESS REAL, "
        "ZISFINISHED INTEGER, ZSTOREID TEXT, ZDATASOURCEIDENTIFIER TEXT, ZLASTOPENDATE REAL, "
        "ZISHIDDEN INTEGER DEFAULT 0)"
    )
    db.execute(
        "CREATE TABLE ZBKCOLLECTION (Z_PK INTEGER, ZTITLE TEXT, ZCOLLECTIONID TEXT, "
        "ZDELETEDFLAG INTEGER)"
    )
    db.execute("CREATE TABLE ZBKCOLLECTIONMEMBER (ZCOLLECTION INTEGER, ZASSET INTEGER)")
    db.executemany(
        "INSERT INTO ZBKLIBRARYASSET (Z_PK, ZASSETID, ZTITLE, ZAUTHOR, ZCONTENTTYPE, ZPATH, "
        "ZSTATE, ZREADINGPROGRESS, ZISFINISHED, ZSTOREID, ZDATASOURCEIDENTIFIER, ZLASTOPENDATE) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ASSETS,
    )
    db.executemany(
        "INSERT INTO ZBKCOLLECTION VALUES (?, ?, ?, 0)",
        [
            (1, "Library", "All_Collection_ID"),
            (2, "PDFs", "Pdfs_Collection_ID"),
            (3, "Finished", "Finished_Collection_ID"),
        ],
    )
    db.executemany(
        "INSERT INTO ZBKCOLLECTIONMEMBER VALUES (?, ?)", [(1, 1), (1, 2), (2, 2), (3, 3)]
    )
    db.commit()
    return db


def test_search_reads_the_live_log_and_filters_by_words_and_collection(tmp_path: Path):
    writer = write_library(tmp_path)
    library = BooksLibrary(tmp_path)
    assert [record.title for record in library.search("", "", 10)] == [
        "Deep Work",
        "Plato",
        "Romeo and Juliet",
    ]
    assert [record.asset_id for record in library.search("NEWPORT", "", 10)] == ["A1"]
    plato = library.search("", "pdfs", 10)[0]
    assert (plato.kind, plato.collections) == ("pdf", ["PDFs"])
    writer.close()


def test_a_book_by_id_marks_a_purchase_store_bought(tmp_path: Path):
    write_library(tmp_path).close()
    library = BooksLibrary(tmp_path)
    romeo = library.book("915")
    assert (romeo.store_bought, romeo.finished, romeo.path) == (True, True, "")
    assert library.book("A1").store_bought is False
    assert library.book("missing") is None


def test_an_unreadable_database_answers_books_is_busy(tmp_path: Path):
    (tmp_path / "BKLibrary-1-test.sqlite").write_bytes(b"half written" * 100)
    with pytest.raises(RuntimeError, match="Books is busy"):
        BooksLibrary(tmp_path).search("", "", 10)


def test_a_read_leaves_the_books_folder_untouched(tmp_path: Path):
    write_library(tmp_path).close()
    for name in ("BKLibrary-1-test.sqlite-wal", "BKLibrary-1-test.sqlite-shm"):
        (tmp_path / name).unlink(missing_ok=True)
    before = sorted(path.name for path in tmp_path.iterdir())
    BooksLibrary(tmp_path).search("", "", 10)
    assert sorted(path.name for path in tmp_path.iterdir()) == before
