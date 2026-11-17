import json
import re
from typing import Any

from jarvis.mac.iwork_app import IWorkApp
from jarvis.mac.iwork_documents import FIND

ADDRESS = re.compile(r"([A-Za-z]+)([1-9][0-9]*)")

TABLE = """function table(d,o){const s=o.sheet?d.sheets.byName(o.sheet):d.sheets[0];
if(!s.exists())throw new Error("JARVIS:No sheet named "+o.sheet+"; the sheets: "+
d.sheets.name().join(", ")+".");const t=o.table?s.tables.byName(o.table):s.tables[0];
if(!t.exists())throw new Error("JARVIS:No table named "+o.table+" on that sheet; its tables: "+
s.tables.name().join(", ")+".");return [s,t]}
"""

READ = FIND + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);const out=[];
const sh=d.sheets();for(let i=0;i<sh.length;i++){const ts=[];const tb=sh[i].tables();
for(let j=0;j<tb.length;j++){ts.push({name:tb[j].name(),rows:tb[j].rows.cells.formattedValue(),
formulas:a[2]==="1"?tb[j].rows.cells.formula():null})}
out.push({name:sh[i].name(),tables:ts})}return JSON.stringify(out)}"""

EDIT = FIND + TABLE + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);
const o=JSON.parse(a[3]);if(a[2]==="add_sheet"){d.sheets.push(app.Sheet({name:o.name}));
return "sheet "+o.name}
const st=table(d,o);const s=st[0];const t=st[1];
if(a[2]==="add_table"){s.tables.push(app.Table({name:o.name,rowCount:o.rows,
columnCount:o.columns}));return "table "+o.name}
if(a[2]==="set_cells"){for(let i=0;i<o.cells.length;i++){
t.cells.byName(o.cells[i][0]).value=o.cells[i][1]}}
else if(a[2]==="add_rows"){t.rowCount=t.rowCount()+o.count}
else if(a[2]==="add_columns"){t.columnCount=t.columnCount()+o.count}
else if(a[2]==="clear"){app.clear(t.ranges.byName(o.range))}
else if(a[2]==="sort"){app.sort(t,{by:t.columns[o.column],direction:o.direction})}
return "table "+t.name()+", "+t.rowCount()+" rows by "+t.columnCount()+" columns"}"""


class NumbersDocument:
    """Reads and edits the sheets and tables of a Numbers document open at a path.

    `read(path, sheet, table, formulas)` returns every table, or those of `sheet` and `table`
    when named, as tab-separated rows of formatted values up to the last filled row and column,
    with each formula under its table when `formulas` holds. `edit(path, op, args)` runs one
    edit on the table that `sheet` and `table` name, the first of each by default: `set_cells`
    (`start`, `values`) writes a 2D array from the cell `start` on, a text that starts with `=`
    entering a formula; `add_rows` and `add_columns` (`count`) grow the table; `clear`
    (`range`) empties a range such as `A1:B3`; `sort` (`column` as a letter, `direction`) sorts
    the rows. `add_sheet` (`name`) and `add_table` (`sheet`, `name`, `rows`, `columns`) add a
    sheet or a table.
    """

    def __init__(self, app: IWorkApp):
        self._app = app

    async def read(self, path: str, sheet: str, table: str, formulas: bool) -> str:
        """Returns the tables of the document at `path` as rows of formatted values."""
        found = json.loads(await self._app.ask(READ, path, "1" if formulas else "0"))
        lines = []
        for page in found:
            if sheet and page["name"] != sheet:
                continue
            for item in page["tables"]:
                if table and item["name"] != table:
                    continue
                lines.append(f"[{page['name']} / {item['name']}]")
                lines.extend(_rows(item["rows"]))
                if formulas:
                    lines.extend(
                        f"{_column(c)}{r + 1}: {value}"
                        for r, row in enumerate(item["formulas"])
                        for c, value in enumerate(row)
                        if value
                    )
        if not lines:
            raise ValueError("No table matches that sheet and table name.")
        return "\n".join(lines)

    async def edit(self, path: str, op: str, args: dict[str, Any]) -> str:
        """Runs one edit on the document at `path` and returns a line naming it."""
        if op == "set_cells":
            column, row = _address(args.pop("start"))
            args["cells"] = [
                [f"{_column(column + c)}{row + r + 1}", value]
                for r, values in enumerate(args.pop("values"))
                for c, value in enumerate(values)
            ]
        if op == "sort":
            args["column"] = _address(f"{args['column']}1")[0]
        reply = await self._app.ask(EDIT, path, op, json.dumps(args))
        return f"Numbers {op} done: {reply}."


def _address(text: str) -> tuple[int, int]:
    match = ADDRESS.fullmatch(text.strip())
    if match is None:
        raise ValueError(f"{text} is no cell address; an address reads like B3.")
    column = 0
    for letter in match.group(1).upper():
        column = column * 26 + ord(letter) - ord("A") + 1
    return column - 1, int(match.group(2)) - 1


def _column(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def _rows(rows: list[list[Any]]) -> list[str]:
    cells = [["" if value is None else str(value) for value in row] for row in rows]
    width = max((c + 1 for row in cells for c, value in enumerate(row) if value), default=0)
    lines = ["\t".join(row[:width]) for row in cells]
    while lines and not lines[-1].strip("\t"):
        lines.pop()
    return lines
