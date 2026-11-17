import json
from typing import Any

from jarvis.mac.iwork_app import IWorkApp
from jarvis.mac.iwork_documents import FIND

SLIDE = """function txt(f){try{const v=f();return v==null?"":String(v)}catch(e){return ""}}
function slide(d,n){const k=d.slides.length;if(!(n>=1&&n<=k))throw new Error(
"JARVIS:The deck holds slides 1 to "+k+"; slide "+n+" lies outside them.");return d.slides[n-1]}
"""

READ = FIND + SLIDE + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);
const ss=d.slides();const out=[];for(let i=0;i<ss.length;i++){const s=ss[i];out.push({n:i+1,
layout:txt(()=>s.baseLayout.name()),title:txt(()=>s.defaultTitleItem.objectText()),
body:txt(()=>s.defaultBodyItem.objectText()),notes:txt(()=>s.presenterNotes()),
skipped:s.skipped(),transition:txt(()=>s.transitionProperties().transitionEffect)})}
return JSON.stringify({layouts:d.slideLayouts.name(),slides:out})}"""

EDIT = FIND + SLIDE + """function fill(s,o){
if(o.title!=null)s.defaultTitleItem.objectText=o.title;
if(o.body!=null)s.defaultBodyItem.objectText=o.body;
if(o.notes!=null)s.presenterNotes=o.notes;if(o.skipped!=null)s.skipped=o.skipped}
function run(a){const app=Application(a[0]);const d=doc(app,a[1]);const o=JSON.parse(a[3]);
let n=o.n;if(a[2]==="add_slide"){const props={};if(o.layout){
const l=d.slideLayouts.byName(o.layout);if(!l.exists())throw new Error("JARVIS:No layout named "+
o.layout+"; the deck's layouts: "+d.slideLayouts.name().join(", ")+".");props.baseLayout=l}
d.slides.push(app.Slide(props));n=d.slides.length;fill(d.slides[n-1],o)}
else if(a[2]==="set_slide"){fill(slide(d,n),o)}
else if(a[2]==="remove_slide"){app.delete(slide(d,n))}
else if(a[2]==="transition"){const s=slide(d,n);const t=s.transitionProperties();
t.transitionEffect=o.effect;if(o.duration!=null)t.transitionDuration=o.duration;
if(o.delay!=null){t.automaticTransition=true;t.transitionDelay=o.delay}
s.transitionProperties=t}
return String(n)+"\\t"+String(d.slides.length)}"""


class KeynoteDocument:
    """Reads and edits the slides of a Keynote deck open at a path.

    `read(path, first, last)` returns the deck's layouts and its slides from `first` to `last`
    (0 for the end), each with its number, layout, title, body, presenter notes, transition
    and skipped flag. `edit(path, op, args)` runs one edit: `add_slide` (`layout`, `title`,
    `body`, `notes`) appends a slide, `set_slide` (`n`, `title`, `body`, `notes`, `skipped`)
    changes the given fields of slide `n`, `remove_slide` (`n`) removes it, and `transition`
    (`n`, `effect`, `duration`, `delay`) sets its transition, automatic after `delay` seconds.
    """

    def __init__(self, app: IWorkApp):
        self._app = app

    async def read(self, path: str, first: int, last: int) -> str:
        """Returns the layouts and the slides `first` to `last` of the deck at `path`."""
        found = json.loads(await self._app.ask(READ, path))
        slides = found["slides"]
        chosen = slides[max(first, 1) - 1 : last or len(slides)]
        lines = [f"{len(slides)} slides. Layouts: {'; '.join(found['layouts'])}."]
        for item in chosen:
            head = f"[Slide {item['n']}] {item['layout']}"
            if item["skipped"]:
                head += ", skipped"
            if item["transition"] not in ("", "no transition effect"):
                head += f", transition {item['transition']}"
            lines.append(head)
            for field in ("title", "body", "notes"):
                if item[field]:
                    lines.append(f"{field.capitalize()}: {item[field]}")
        return "\n".join(lines)

    async def edit(self, path: str, op: str, args: dict[str, Any]) -> str:
        """Runs one edit on the deck at `path` and returns a line naming it."""
        reply = await self._app.ask(EDIT, path, op, json.dumps(args))
        number, total = reply.split("\t")
        return f"Keynote {op} done on slide {number}; the deck holds {total} slides."
