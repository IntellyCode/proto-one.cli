import json
import shutil
import subprocess

import pytest

from jarvis.mac.iwork.iwork_content import EDIT, OUTLINE, PLACE, IWorkContent
from tests.mac.iwork_fakes import FakeApp


async def test_set_cells_sends_one_address_per_value_from_the_start():
    app = FakeApp("Numbers", replies={EDIT: "table T, 5 rows by 28 columns"})
    line = await IWorkContent().edit(
        app, "/w/n.numbers", "set_cells", {"start": "z2", "values": [[1, "=A1"], ["x"]]}
    )
    script, (path, op, fields, kind) = app.calls[0]
    assert json.loads(fields) == {"cells": [["Z2", 1], ["AA2", "=A1"], ["Z3", "x"]]}
    assert (script, path, op, kind) == (EDIT, "/w/n.numbers", "set_cells", "Numbers")
    assert line == "Numbers set_cells done: table T, 5 rows by 28 columns."


async def test_columns_become_indexes_and_colours_become_16_bit_lists():
    app = FakeApp("Pages")
    await IWorkContent().edit(
        app, "/w/a.pages", "set_range", {"range": "B2", "props": {"text_color": "#FF0080"}}
    )
    await IWorkContent().edit(app, "/w/a.pages", "column_width", {"column": "C", "width": 90})
    assert json.loads(app.calls[0][1][2]) == {
        "range": "B2",
        "props": {"text_color": [65535, 0, 32896]},
    }
    assert json.loads(app.calls[1][1][2]) == {"column": 2, "width": 90}


async def test_a_bad_colour_answers_its_form():
    with pytest.raises(ValueError, match="#FF8800"):
        await IWorkContent().edit(
            FakeApp("Pages"), "/w/a.pages", "set_item", {"item": "shape", "props": {"color": "red"}}
        )


async def test_outline_lists_tables_and_items_per_slide():
    places = [
        {"tables": [], "items": []},
        {
            "tables": [{"name": "T", "rows": [["1", None], [None, None]]}],
            "items": [
                {"item": "chart", "index": 1, "position": "10,20", "size": "300x200", "text": ""}
            ],
        },
    ]
    app = FakeApp("Keynote", replies={OUTLINE: json.dumps(places)})
    assert await IWorkContent().outline(app, "/w/d.key") == (
        "[Slide 2]\nTable T:\n1\nchart 1 at 10,20, 300x200"
    )


FAKE_MERGED_TABLE = """
const merges=[["A1","B1","C1"]];const vals={A1:"Q1 Sales",B1:"",C1:""};
function topOf(a){for(const m of merges)if(m.includes(a))return m[0];return a}
function cell(a){return {name:()=>topOf(a),set value(v){vals[a]=v}}}
function addrs(r){const [s,e]=r.split(":");const out=[];
for(let c=ci(s.match(/[A-Z]+/)[0]);c<=ci(e.match(/[A-Z]+/)[0]);c++)out.push(cn(c)+"1");return out}
const t={columnCount:()=>3,rowCount:()=>1,cells:{byName:cell},
ranges:{byName:(r)=>({cells:()=>addrs(r).map(cell)})}};
const app={unmerge:()=>{merges.length=0},merge:()=>{merges.push(["A1","B1","C1"])}};
for(const [a,v] of CELLS)write(app,t,a,v);
console.log(JSON.stringify(vals));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the JXA write script under node")
def test_set_cells_row_over_merged_header_keeps_the_header():
    cells = [["A1", "Q1 Sales"], ["B1", ""], ["C1", ""]]
    script = PLACE + f"const CELLS={json.dumps(cells)};" + FAKE_MERGED_TABLE
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout)["A1"] == "Q1 Sales", out.stdout
