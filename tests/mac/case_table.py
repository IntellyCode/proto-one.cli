"""A table test's recorded outcomes: a JSON object with one case per line.

`RECORD=1 uv run pytest -n 0 <test file>` writes what the cases produce now.
"""

import json
import os
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any


def check(
    path: Path,
    cases: Collection[str],
    case: str,
    found: Any,
    same: Callable[[Any], Any] = lambda value: value,
):
    """Asserts that `found` is what the table records for `case`.

    Args:
        path: The table.
        cases: The name of every case of the test, which names the rows the table keeps.
        case: The case run.
        found: What it produced, as JSON values.
        same: Maps both sides to the form that is compared.
    """
    if os.environ.get("RECORD"):
        write(path, {**_read(path), case: found}, cases)
    assert same(found) == same(_read(path).get(case))


def write(path: Path, rows: dict[str, Any], cases: Collection[str]):
    """Writes the rows of `cases`, sorted, one to a line."""
    lines = (
        f"{json.dumps(name)}: {json.dumps(rows[name], sort_keys=True)}"
        for name in sorted(cases)
        if name in rows
    )
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n")


def check_rows(path: Path, cases: Collection[str]):
    """Asserts that the table holds a row for each case and no other."""
    assert set(_read(path)) == set(cases)


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}
