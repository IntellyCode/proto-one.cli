import sqlite3

import pytest

from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.read_back import require, verify


def table() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE things (id TEXT, value TEXT)")
    connection.executemany("INSERT INTO things VALUES (?, ?)", [("A", "one"), ("B", "two")])
    return connection


def test_require_returns_the_rows_of_every_id():
    rows = require(table(), "things", "id", ["A", "B"])
    assert {row["id"] for row in rows} == {"A", "B"}


def test_require_names_every_absent_id_sorted():
    with pytest.raises(ValueError) as error:
        require(table(), "things", "id", ["B", "D", "C"])
    assert "things holds no row with id C, D" in str(error.value)


def test_verify_accepts_rows_that_match():
    verify(table(), "things", ("id",), [{"id": "A", "value": "one"}])


def test_verify_names_an_absent_row():
    with pytest.raises(LostWriteError) as error:
        verify(table(), "things", ("id",), [{"id": "Z", "value": "x"}])
    assert error.value.table == "things"
    assert error.value.ids == ["Z"]


def test_verify_names_a_row_with_another_value_by_its_joined_keys():
    with pytest.raises(LostWriteError) as error:
        verify(table(), "things", ("id",), [{"id": "A", "value": "different"}])
    assert error.value.table == "things"
    assert error.value.ids == ["A"]
