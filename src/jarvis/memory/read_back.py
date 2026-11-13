import json
import sqlite3

from jarvis.memory.lost_write_error import LostWriteError


def require(
    connection: sqlite3.Connection, table: str, key: str, ids: list[str]
) -> list[sqlite3.Row]:
    """Returns the rows of `table` whose column `key` holds one of `ids`.

    Raises:
        ValueError: An id of `ids` names no row of `table`.
    """
    rows = connection.execute(
        f"SELECT * FROM {table} WHERE {key} IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),),
    ).fetchall()
    absent = sorted(set(ids) - {row[key] for row in rows})
    if absent:
        raise ValueError(f"{table} holds no row with {key} {', '.join(absent)}")
    return rows


def verify(
    connection: sqlite3.Connection, table: str, keys: tuple[str, ...], rows: list[dict]
) -> None:
    """Reads back each of `rows` from `table` by its `keys` columns and compares every column.

    Raises:
        LostWriteError: A row is absent from `table` or holds another value in one of its
            columns; the error names `table` and the `keys` of each such row, joined by `/`.
    """
    match = " AND ".join(f"{key} = ?" for key in keys)
    lost = []
    for row in rows:
        stored = connection.execute(
            f"SELECT {', '.join(row)} FROM {table} WHERE {match}", [row[key] for key in keys]
        ).fetchone()
        if stored is None or tuple(stored) != tuple(row.values()):
            lost.append("/".join(str(row[key]) for key in keys))
    if lost:
        raise LostWriteError(table, lost)
