import json
from typing import Any

from jarvis.mac.iwork.iwork_app import IWorkApp
from jarvis.mac.iwork.iwork_content import PLACE, address, column_name, rows
from jarvis.mac.iwork.iwork_documents import FIND

READ = (
    FIND
    + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);const out=[];
const sh=d.sheets();for(let i=0;i<sh.length;i++){const ts=[];const tb=sh[i].tables();
for(let j=0;j<tb.length;j++){ts.push({name:tb[j].name(),rows:tb[j].rows.cells.formattedValue(),
formulas:a[2]==="1"?tb[j].rows.cells.formula():null})}
out.push({name:sh[i].name(),tables:ts})}return JSON.stringify(out)}"""
)

EDIT = (
    FIND
    + PLACE
    + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);
const op=a[2];const o=JSON.parse(a[3]);
if(op==="add_sheet"){d.sheets.push(app.Sheet({name:o.name}));return "sheet "+o.name+" added"}
const s=place(d,o,"Numbers");
if(op==="delete_sheet"){const n=s.name();app.delete(s);return "sheet "+n+" deleted"}
if(op==="rename_sheet"){s.name=o.name;return "sheet renamed "+o.name}
const t=table(s,o);
if(op==="transpose")app.transpose(t);
else if(op==="remove"){app.remove(o.row?t.rows[o.row-1]:t.columns[o.column])}
else{const at=t.ranges.byName(o.cell);if(op==="add_row_above")app.addRowAbove(at);
else if(op==="add_row_below")app.addRowBelow(at);
else if(op==="add_column_before")app.addColumnBefore(at);else app.addColumnAfter(at)}
return "table "+t.name()+", "+t.rowCount()+" rows by "+t.columnCount()+" columns"}"""
)


class NumbersDocument:
    """Reads a Numbers document's tables and runs the edits only Numbers has.

    `read(path, sheet, table, formulas)` returns every table, or those of `sheet` and `table`
    when named, as tab-separated rows of formatted values up to the last filled row and column,
    with each formula under its table when `formulas` holds. `edit(path, op, args)` runs one
    edit: `add_sheet` (`name`), `delete_sheet` and `rename_sheet` (`sheet`, `name`); on the
    table `sheet` and `table` name, `transpose`, `remove` (`row` number or `column` letter),
    and `add_row_above`, `add_row_below`, `add_column_before`, `add_column_after` beside the
    cell `cell`.
    """

    def __init__(self, app: IWorkApp):
        self._app = app

    async def read(self, path: str, sheet: str, table: str, formulas: bool) -> str:
        """Returns the tables of the document at `path` as rows of formatted values."""
        found = json.loads(await self._app.run(READ, path, "1" if formulas else "0"))
        lines = []
        for page in found:
            if sheet and page["name"] != sheet:
                continue
            for item in page["tables"]:
                if table and item["name"] != table:
                    continue
                lines.append(f"[{page['name']} / {item['name']}]")
                lines.extend(rows(item["rows"]))
                if formulas:
                    lines.extend(
                        f"{column_name(c)}{r + 1}: {value}"
                        for r, row in enumerate(item["formulas"])
                        for c, value in enumerate(row)
                        if value
                    )
        if not lines:
            raise ValueError("No table matches that sheet and table name.")
        return "\n".join(lines)

    async def edit(self, path: str, op: str, args: dict[str, Any]) -> str:
        """Runs one Numbers edit on the document at `path` and returns a line naming it."""
        fields = dict(args)
        if "column" in fields:
            fields["column"] = address(f"{fields['column']}1")[0]
        reply = await self._app.run(EDIT, path, op, json.dumps(fields))
        return f"Numbers {op} done: {reply}."
