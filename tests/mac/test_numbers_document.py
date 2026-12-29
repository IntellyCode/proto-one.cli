import json

import pytest

from jarvis.mac.iwork.numbers_document import EDIT, READ, NumbersDocument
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


async def test_remove_sends_the_column_index():
    app = FakeApp("Numbers", replies={EDIT: "table T, 3 rows by 2 columns"})
    line = await NumbersDocument(app).edit("/w/n.numbers", "remove", {"column": "C"})
    assert app.calls == [(EDIT, ("/w/n.numbers", "remove", '{"column": 2}'))]
    assert line == "Numbers remove done: table T, 3 rows by 2 columns."
