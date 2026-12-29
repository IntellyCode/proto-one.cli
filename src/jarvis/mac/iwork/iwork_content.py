import json
import re
from typing import Any

from jarvis.mac.iwork.iwork_app import IWorkApp
from jarvis.mac.iwork.iwork_documents import FIND

ADDRESS = re.compile(r"([A-Za-z]+)([1-9][0-9]*)")
HEX = re.compile(r"#?([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})")

PLACE = """function cam(k){return k.replace(/_(\\w)/g,(m,c)=>c.toUpperCase())}
function setAll(obj,p){for(const k in p){const v=p[k];
obj[cam(k)]=Array.isArray(v)&&v.length===2&&/position|point/.test(k)?{x:v[0],y:v[1]}:v}}
function place(d,o,kind){if(kind==="Keynote"){const k=d.slides.length;const n=o.n||1;
if(!(n>=1&&n<=k))throw new Error("JARVIS:The deck holds slides 1 to "+k+"; slide "+n+
" lies outside them.");return d.slides[n-1]}
if(kind==="Numbers"){const s=o.sheet?d.sheets.byName(o.sheet):d.sheets[0];
if(!s.exists())throw new Error("JARVIS:No sheet named "+o.sheet+"; the sheets: "+
d.sheets.name().join("; ")+".");return s}
const k=d.pages.length;const n=o.page||1;if(!(n>=1&&n<=k))throw new Error(
"JARVIS:The document holds pages 1 to "+k+"; page "+n+" lies outside them.");return d.pages[n-1]}
function table(c,o){const t=o.table?c.tables.byName(o.table):c.tables[0];
if(!t.exists())throw new Error("JARVIS:No table "+(o.table||"")+" in that place; its tables: "+
c.tables.name().join("; ")+".");return t}
function cn(i){let s="";i+=1;while(i){s=String.fromCharCode(65+(i-1)%26)+s;
i=Math.floor((i-1)/26)}return s}
function ci(s){let c=0;for(const ch of s)c=c*26+ch.charCodeAt(0)-64;return c-1}
function region(t,addr){const top=t.cells.byName(addr).name();const m=/^([A-Z]+)(\\d+)$/.exec(top);
const c=ci(m[1]),r=+m[2];let c2=c,r2=r;
while(c2+1<t.columnCount()&&t.cells.byName(cn(c2+1)+r).name()===top)c2++;
while(r2+1<=t.rowCount()&&t.cells.byName(cn(c)+(r2+1)).name()===top)r2++;
return {top:top,range:cn(c)+r+":"+cn(c2)+r2,merged:c2>c||r2>r}}
function write(app,t,addr,v){const g=region(t,addr);if(g.top!==addr)return g.top;
if(!g.merged){t.cells.byName(g.top).value=v;return ""}const rg=t.ranges.byName(g.range);
app.unmerge(rg);const cs=rg.cells();for(let i=1;i<cs.length;i++)cs[i].value="";
t.cells.byName(g.top).value=v;app.merge(rg);return ""}
const KINDS={text_item:["textItems","TextItem"],shape:["shapes","Shape"],image:["images","Image"],
line:["lines","Line"],movie:["movies","Movie"],audio_clip:["audioClips","AudioClip"],
chart:["charts","Chart"],group:["groups","Group"]};
function item(c,o){const els=c[KINDS[o.item][0]];const i=(o.index||1)-1;
if(!(i>=0&&i<els.length))throw new Error("JARVIS:That place holds "+els.length+" "+o.item+
" items; item "+(i+1)+" lies outside them.");return els[i]}
"""

EDIT = (
    FIND
    + PLACE
    + """function styled(it,p){const st={};for(const k of ["font","size","color"]){
if(p[k]!=null){st[k]=p[k];delete p[k]}}if(p.text!=null){it.objectText=p.text;delete p.text}
setAll(it,p);for(const k in st)it.objectText[k]=st[k]}
function run(a){const app=Application(a[0]);const d=doc(app,a[1]);const op=a[2];
const o=JSON.parse(a[3]);const kind=a[4];
if(op==="set_document"){const p=o.props;
if(p.theme!=null){d.documentTheme=app.themes.byName(p.theme);
delete p.theme}if(p.active_sheet!=null){d.activeSheet=d.sheets.byName(p.active_sheet);
delete p.active_sheet}if(p.current_slide!=null){d.currentSlide=d.slides[p.current_slide-1];
delete p.current_slide}setAll(d,p);return "document properties set"}
const c=place(d,o,kind);
if(op==="add_table"){c.tables.push(app.Table({name:o.name,rowCount:o.rows,columnCount:o.columns}));
return "table "+o.name+" added; the place holds "+c.tables.length+" tables"}
if(op==="add_item"){const k=KINDS[o.item];c[k[0]].push(app[k[1]](o.file?{file:Path(o.file)}:{}));
styled(c[k[0]][c[k[0]].length-1],Object.assign({},o.props||{}));
return o.item+" "+c[k[0]].length+" added"}
if(op==="set_item"){styled(item(c,o),Object.assign({},o.props));
return o.item+" "+(o.index||1)+" set"}
if(op==="delete_item"){app.delete(item(c,o));return o.item+" "+(o.index||1)+" deleted"}
const t=table(c,o);
if(op==="delete_table"){const n=t.name();app.delete(t);return "table "+n+" deleted"}
if(op==="set_table"){const p=Object.assign({},o.props);const name=p.name;delete p.name;setAll(t,p);
if(name!=null){t.name=name;return "table renamed "+name}}
else if(op==="set_cells"){const skip=[];for(let i=0;i<o.cells.length;i++){
const top=write(app,t,o.cells[i][0],o.cells[i][1]);if(top)skip.push(o.cells[i][0]+" (in "+top+")")}
if(skip.length)return "table "+t.name()+"; cells inside a merged range stay as they are: "+
skip.join(", ")+"; a merged range takes its value at its top-left cell"}
else if(op==="set_range"){const r=t.ranges.byName(o.range);
if("value" in o)write(app,t,r.cells[0].name(),o.value);setAll(r,o.props||{})}
else if(op==="merge"||op==="unmerge"||op==="clear"){try{app[op](t.ranges.byName(o.range))}
catch(e){throw new Error("JARVIS:"+o.range+": "+e.message+". A merge stays inside one of the "+
"header rows, the header columns, the footer rows or the body.")}}
else if(op==="sort"){const p={by:t.columns[o.column],direction:o.direction};
if(o.range)p.inRows=t.ranges.byName(o.range);app.sort(t,p)}
else if(op==="add_rows"){t.rowCount=t.rowCount()+o.count}
else if(op==="add_columns"){t.columnCount=t.columnCount()+o.count}
else if(op==="delete_rows"){for(let i=0;i<(o.count||1);i++)app.delete(t.rows[o.row-1])}
else if(op==="delete_columns"){for(let i=0;i<(o.count||1);i++)app.delete(t.columns[o.column])}
else if(op==="row_height"){t.rows[o.row-1].height=o.height}
else if(op==="column_width"){t.columns[o.column].width=o.width}
return "table "+t.name()+", "+t.rowCount()+" rows by "+t.columnCount()+" columns"}"""
)

OUTLINE = (
    FIND
    + PLACE
    + """function txt(f){
try{const v=f();return v==null?"":String(v)}catch(e){return ""}}
function run(a){const app=Application(a[0]);const d=doc(app,a[1]);const kind=a[2];const out=[];
const places=kind==="Keynote"?d.slides():kind==="Numbers"?d.sheets():d.pages();
for(let i=0;i<places.length;i++){const c=places[i];const entry={tables:[],items:[]};
const ts=c.tables();for(let j=0;j<ts.length;j++){entry.tables.push({name:ts[j].name(),
rows:ts[j].rows.cells.formattedValue()})}
for(const k in KINDS){const els=c[KINDS[k][0]]();for(let j=0;j<els.length;j++){
entry.items.push({item:k,index:j+1,position:txt(()=>els[j].position().x+","+els[j].position().y),
size:txt(()=>els[j].width()+"x"+els[j].height()),text:txt(()=>els[j].objectText())})}}
out.push(entry)}return JSON.stringify(out)}"""
)


class IWorkContent:
    """Edits the tables, items and document properties every iWork app shares.

    A place is page `page` in Pages, slide `n` in Keynote and `sheet` in Numbers, the first
    page, slide or sheet by default; a table is `table` by name, the place's first
    by default. `edit(app, path, op, args)` runs one op: `add_table`, `delete_table`,
    `set_table` (`props`), `set_cells` (`start`, `values`, a text starting with `=` entering a
    formula), `set_range` (`range`, `value` written to its top-left cell, `props` such as
    `format`, `font_name`, `font_size`, `text_color`, `background_color`, `alignment`,
    `vertical_alignment`, `text_wrap`), `merge`, `unmerge`, `clear` (`range`), `sort`
    (`column`, `direction`, `range`), `add_rows`, `add_columns` (`count`), `delete_rows`
    (`row`, `count`), `delete_columns` (`column`, `count`), `row_height` (`row`, `height`),
    `column_width` (`column`, `width`), `add_item`, `set_item`, `delete_item` (`item`, `index`,
    `props`, `file`) and `set_document` (`props`). A merged range takes a value at its top-left
    cell: the range unmerges, its other cells empty, the top-left cell takes the value and the
    range merges again, the form Numbers keeps merged; `set_cells` skips the other cells of a
    merged range and names them, and `set_range` writes its value at the top-left cell. Columns
    are letters and colours `#RRGGBB`. `outline(app, path)` returns every place's tables and
    items.
    """

    async def edit(self, app: IWorkApp, path: str, op: str, args: dict[str, Any]) -> str:
        """Runs one shared op on the document at `path` and returns a line naming it."""
        fields = dict(args)
        if op == "set_cells":
            column, row = address(fields.pop("start"))
            fields["cells"] = [
                [f"{column_name(column + c)}{row + r + 1}", value]
                for r, values in enumerate(fields.pop("values"))
                for c, value in enumerate(values)
            ]
        if "column" in fields:
            fields["column"] = address(f"{fields['column']}1")[0]
        if "props" in fields:
            fields["props"] = {
                key: colour(value) if key.endswith("color") else value
                for key, value in fields["props"].items()
            }
        reply = await app.run(EDIT, path, op, json.dumps(fields), app.name)
        return f"{app.name} {op} done: {reply}."

    async def outline(self, app: IWorkApp, path: str) -> str:
        """Returns the tables and items of every place of the document at `path`."""
        places = json.loads(await app.run(OUTLINE, path, app.name))
        label = {"Keynote": "Slide", "Numbers": "Sheet"}.get(app.name, "Page")
        lines = []
        for number, place in enumerate(places, 1):
            if not place["tables"] and not place["items"]:
                continue
            lines.append(f"[{label} {number}]")
            for table in place["tables"]:
                lines.append(f"Table {table['name']}:")
                lines.extend(rows(table["rows"]))
            for entry in place["items"]:
                text = f" «{entry['text']}»" if entry["text"] else ""
                lines.append(
                    f"{entry['item']} {entry['index']} at {entry['position']}, "
                    f"{entry['size']}{text}"
                )
        return "\n".join(lines) or "The document holds no tables or items."


def rows(values: list[list[Any]]) -> list[str]:
    """Returns tab-separated rows up to the last filled row and column."""
    cells = [["" if value is None else str(value) for value in row] for row in values]
    width = max((c + 1 for row in cells for c, value in enumerate(row) if value), default=0)
    lines = ["\t".join(row[:width]) for row in cells]
    while lines and not lines[-1].strip("\t"):
        lines.pop()
    return lines


def address(text: str) -> tuple[int, int]:
    """Returns the zero-based column and row of a cell address such as B3."""
    match = ADDRESS.fullmatch(text.strip())
    if match is None:
        raise ValueError(f"{text} is no cell address; an address reads like B3.")
    column = 0
    for letter in match.group(1).upper():
        column = column * 26 + ord(letter) - ord("A") + 1
    return column - 1, int(match.group(2)) - 1


def column_name(index: int) -> str:
    """Returns the letters of the zero-based column `index`."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def colour(text: str) -> list[int]:
    """Returns `#RRGGBB` as the 16-bit RGB list the apps take."""
    match = HEX.fullmatch(text.strip())
    if match is None:
        raise ValueError(f"{text} is no colour; a colour reads like #FF8800.")
    return [int(part, 16) * 257 for part in match.groups()]
