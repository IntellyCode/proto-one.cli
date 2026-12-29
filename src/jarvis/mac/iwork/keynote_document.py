import json
from typing import Any

from jarvis.mac.iwork.iwork_app import IWorkApp
from jarvis.mac.iwork.iwork_documents import FIND, ID

SLIDE = """function txt(f){try{const v=f();return v==null?"":String(v)}catch(e){return ""}}
function slide(d,n){const k=d.slides.length;if(!(n>=1&&n<=k))throw new Error(
"JARVIS:The deck holds slides 1 to "+k+"; slide "+n+" lies outside them.");return d.slides[n-1]}
function layout(d,name){const l=d.slideLayouts.byName(name);if(!l.exists())throw new Error(
"JARVIS:No layout named "+name+"; the deck's layouts: "+d.slideLayouts.name().join("; ")+".");
return l}
"""

READ = (
    FIND
    + SLIDE
    + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);
const ss=d.slides();const out=[];for(let i=0;i<ss.length;i++){const s=ss[i];out.push({n:i+1,
layout:txt(()=>s.baseLayout.name()),title:txt(()=>s.defaultTitleItem.objectText()),
body:txt(()=>s.defaultBodyItem.objectText()),notes:txt(()=>s.presenterNotes()),
skipped:s.skipped(),transition:txt(()=>s.transitionProperties().transitionEffect)})}
return JSON.stringify({layouts:d.slideLayouts.name(),slides:out})}"""
)

EDIT = (
    FIND
    + SLIDE
    + """function fill(d,s,o){if(o.layout!=null)s.baseLayout=layout(d,o.layout);
if(o.title_showing!=null)s.titleShowing=o.title_showing;
if(o.body_showing!=null)s.bodyShowing=o.body_showing;
if(o.title!=null)s.defaultTitleItem.objectText=o.title;
if(o.body!=null)s.defaultBodyItem.objectText=o.body;
if(o.notes!=null)s.presenterNotes=o.notes;if(o.skipped!=null)s.skipped=o.skipped}
function run(a){const app=Application(a[0]);const d=doc(app,a[1]);const o=JSON.parse(a[3]);
let n=o.n;const op=a[2];if(op==="add_slide"){const props={};
if(o.layout)props.baseLayout=layout(d,o.layout);d.slides.push(app.Slide(props));
n=d.slides.length;const p=Object.assign({},o);delete p.layout;fill(d,d.slides[n-1],p)}
else if(op==="set_slide"){fill(d,slide(d,n),o)}
else if(op==="remove_slide"){app.delete(slide(d,n))}
else if(op==="transition"){const s=slide(d,n);const t=s.transitionProperties();
t.transitionEffect=o.effect;if(o.duration!=null)t.transitionDuration=o.duration;
if(o.delay!=null)t.transitionDelay=o.delay;
if(o.automatic!=null)t.automaticTransition=o.automatic;
else if(o.delay!=null)t.automaticTransition=true;
s.transitionProperties=t}
else if(op==="make_image_slides"){const p={files:o.files.map(f=>Path(f)),
setTitles:!!o.set_titles};if(o.layout)p.slideLayout=layout(d,o.layout);
app.makeImageSlides(d,p);n=d.slides.length}
else if(op==="play"){if(o.action==="start")app.start(d,{from:slide(d,n||1)});
else if(o.action==="next")app.showNext();else if(o.action==="previous")app.showPrevious();
else if(o.action==="stop")app.stop(d);
else app[o.action.replace(/_(\\w)/g,(m,c)=>c.toUpperCase())](d);
return String(n||0)+"\\t"+String(d.slides.length)+"\\t"+String(app.playing())}
else if(op==="duplicate_slide"){const s=slide(d,n);const at=slide(d,o.to!=null?o.to:n);
app.duplicate(s,{to:at.after});n=(o.to!=null?o.to:n)+1}
else{slide(d,n);slide(d,o.to)}
return String(n)+"\\t"+String(d.slides.length)}"""
)

ARRANGE = """on run argv
	set {bundle, docId, n, target} to argv
	tell application "Keynote"
		set d to first document whose id is docId
		set n to n as integer
		set target to target as integer
		if target < n then
			move slide n of d to before slide target of d
		else
			move slide n of d to after slide target of d
		end if
		return (count slides of d) as text
	end tell
end run"""


class KeynoteDocument:
    """Reads and edits the slides of a Keynote deck open at a path, and plays it.

    `read(path, first, last)` returns the deck's layouts and its slides from `first` to `last`
    (0 for the end), each with its number, layout, title, body, presenter notes, transition
    and skipped flag. `edit(path, op, args)` runs one edit: `add_slide` (`layout`, `title`,
    `body`, `notes`) appends a slide; `set_slide` (`n` with `layout`, `title`, `body`, `notes`,
    `skipped`, `title_showing`, `body_showing`) changes the given fields; `remove_slide` (`n`);
    `duplicate_slide` (`n`, placed after slide `to`, slide `n` by default); `move_slide` (`n`,
    `to`), which runs as AppleScript, the form that keeps every slide; `transition` (`n`,
    `effect`, `duration`, `delay`, `automatic`, true or false, true by default when a delay is
    given);
    `make_image_slides` (`files`, `set_titles`, `layout`); and `play` (`action`: `start` from
    slide `n`, `next`, `previous`, `stop`, or a slide switcher command).
    """

    def __init__(self, app: IWorkApp):
        self._app = app

    async def read(self, path: str, first: int, last: int) -> str:
        """Returns the layouts and the slides `first` to `last` of the deck at `path`."""
        found = json.loads(await self._app.run(READ, path))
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
        reply = await self._app.run(EDIT, path, op, json.dumps(args))
        if op == "move_slide":
            document_id = await self._app.run(ID, path)
            total = await self._app.run_applescript(
                ARRANGE, document_id, str(args["n"]), str(args["to"])
            )
            return f"Keynote move_slide done; the deck holds {total} slides."
        if op == "play":
            _, total, playing = reply.split("\t")
            state = "plays" if playing == "true" else "rests"
            return f"Keynote {args['action']} done; the {total}-slide show {state}."
        number, total = reply.split("\t")
        return f"Keynote {op} done on slide {number}; the deck holds {total} slides."
