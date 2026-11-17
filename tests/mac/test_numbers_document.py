import json

import pytest

from jarvis.mac.numbers_document import EDIT, READ, NumbersDocument
from tests.mac.iwork_fakes import FakeApp


async def test_read_returns_rows_and_formulas_of_the_named_table():
    reply = json.dumps(
        [
            {
                "name": "Sheet 1",
                "tables": [
                    {
                        "name": "Table 1",
                        "rows": [["1", None, None], ["2", "3", None], [None, None, None]],
                        "formulas": [[None, None, None], [None, "=SUM(A1:A2)", None], [None] * 3],
                    }
                ],
            }
        ]
    )
    numbers = NumbersDocument(FakeApp("Numbers", replies={READ: reply}))
    assert await numbers.read("/w/n.numbers", "Sheet 1", "", True) == (
        "[Sheet 1 / Table 1]\n1\t\n2\t3\nB2: =SUM(A1:A2)"
    )
    with pytest.raises(ValueError, match="No table matches"):
        await numbers.read("/w/n.numbers", "Sheet 9", "", False)


async def test_set_cells_sends_one_address_per_value_from_the_start():
    app = FakeApp("Numbers", replies={EDIT: "table T, 5 rows by 28 columns"})
    line = await NumbersDocument(app).edit(
        "/w/n.numbers", "set_cells", {"start": "z2", "values": [[1, "=A1"], ["x"]]}
    )
    sent = json.loads(app.calls[0][1][2])
    assert sent == {"cells": [["Z2", 1], ["AA2", "=A1"], ["Z3", "x"]]}
    assert line == "Numbers set_cells done: table T, 5 rows by 28 columns."


async def test_sort_sends_the_column_index():
    app = FakeApp("Numbers")
    await NumbersDocument(app).edit(
        "/w/n.numbers", "sort", {"column": "C", "direction": "ascending"}
    )
    assert json.loads(app.calls[0][1][2]) == {"column": 2, "direction": "ascending"}
