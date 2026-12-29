import sqlite3
from pathlib import Path

from jarvis.mac.books.book_notes import EPOCH, BookNotes

ROWS = [
    ("B1", 2, 0, "epubcfi(/6/20[chapter005]!/4/54/3,:406,:461)", "Truth first.", "Rule 8", 9, 200),
    ("B1", 2, 0, "epubcfi(/6/4[intro]!/4/2,:0,:9)", "An opening.", None, 1, 300),
    ("B1", 2, 1, "epubcfi(/6/8[ch1]!/4/2,:0,:9)", "Removed.", None, 3, 100),
    ("B1", 3, 0, "epubcfi(/6/8[ch1]!/4/2,:0,:1)", None, None, 3, 400),
    ("B2", 2, 0, "epubcfi(/6/2[a]!/4/2,:0,:9)", "Other book.", None, 0, 500),
]


def write_notes(directory: Path):
    """Writes an AEAnnotation-shaped database."""
    with sqlite3.connect(directory / "AEAnnotation_v1_local.sqlite") as db:
        db.execute(
            "CREATE TABLE ZAEANNOTATION (ZANNOTATIONASSETID TEXT, ZANNOTATIONTYPE INTEGER, "
            "ZANNOTATIONDELETED INTEGER, ZANNOTATIONLOCATION TEXT, ZANNOTATIONSELECTEDTEXT TEXT, "
            "ZANNOTATIONNOTE TEXT, ZPLLOCATIONRANGESTART INTEGER, ZANNOTATIONCREATIONDATE REAL)"
        )
        db.executemany("INSERT INTO ZAEANNOTATION VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ROWS)


def test_highlights_of_a_book_come_in_reading_order_with_their_chapter(tmp_path: Path):
    write_notes(tmp_path)
    notes = BookNotes(tmp_path)
    assert notes.highlights("B1", "", 10) == [
        ("B1", 1, 300 + EPOCH, "An opening.", ""),
        ("B1", 9, 200 + EPOCH, "Truth first.", "Rule 8"),
    ]
    assert [row[3] for row in notes.highlights("B1", "rule", 10)] == ["Truth first."]
    assert notes.count("B1") == 2


def test_highlights_of_the_library_come_newest_first(tmp_path: Path):
    write_notes(tmp_path)
    assert [row[0] for row in BookNotes(tmp_path).highlights("", "", 2)] == ["B2", "B1"]
