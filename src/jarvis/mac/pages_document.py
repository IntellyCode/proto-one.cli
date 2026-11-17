import json
from typing import Any

from jarvis.mac.iwork_app import IWorkApp
from jarvis.mac.iwork_content import colour
from jarvis.mac.iwork_documents import FIND, ID

READ = FIND + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);
const out={sections:[],placeholders:[]};const ss=d.sections();
for(let i=0;i<ss.length;i++)out.sections.push(ss[i].bodyText());
try{out.placeholders=d.placeholderTexts.tag()}catch(e){}return JSON.stringify(out)}"""

LOCATE = FIND + """function run(a){const d=doc(Application(a[0]),a[1]);const o=JSON.parse(a[3]);
const ps=d.bodyText.paragraphs();if(a[2]==="append"){if(!ps.length)return JSON.stringify(
{n:0,text:o.text});return JSON.stringify({n:ps.length,text:ps[ps.length-1]+"\\n"+o.text})}
const b=d.bodyText();const i=b.indexOf(o.find);
if(i<0)throw new Error("JARVIS:The body holds the passage «"+o.find+"» nowhere.");
if(b.indexOf(o.find,i+1)>=0)throw new Error("JARVIS:The passage «"+o.find+
"» appears more than once; quote enough of it to name one place.");
for(let j=0;j<ps.length;j++){if(ps[j].indexOf(o.find)>=0)return JSON.stringify(
{n:j+1,text:ps[j].replace(o.find,()=>o.text)})}
throw new Error("JARVIS:The passage «"+o.find+"» spans paragraphs; quote a passage inside one.")}"""

FORMAT = FIND + """function run(a){const d=doc(Application(a[0]),a[1]);const o=JSON.parse(a[3]);
function nth(els,i,what){const k=els.length;if(!(i>=1&&i<=k))throw new Error("JARVIS:The document "+
"holds "+what+" 1 to "+k+"; "+what+" "+i+" lies outside them.");return els[i-1]}
if(a[2]==="set_section"){nth(d.sections,o.section,"sections").bodyText=o.text}
else if(a[2]==="set_page"){nth(d.pages,o.page,"pages").bodyText=o.text}
else if(a[2]==="retag_placeholder"){const p=d.placeholderTexts.whose({tag:o.tag});
if(!p.length)throw new Error("JARVIS:The document holds no placeholder tagged "+o.tag+".");
p[0].tag=o.new_tag}
else{const p=nth(d.bodyText.paragraphs,o.paragraph,"paragraphs");if(o.font!=null)p.font=o.font;
if(o.size!=null)p.size=o.size;if(o.color!=null)p.color=o.color}
return String(d.bodyText().length)}"""

WRITE = """on run argv
	set {bundle, docId, target, newText} to argv
	tell application "Pages"
		set d to first document whose id is docId
		if target is "body" then
			set body text of d to newText
		else if target is "0" then
			set body text of d to newText
		else if target starts with "tag:" then
			set tagName to text 5 thru -1 of target
			set (first placeholder text of body text of d whose tag is tagName) to newText
		else
			set paragraph (target as integer) of body text of d to newText
		end if
		return (count characters of body text of d) as text
	end tell
end run"""


class PagesDocument:
    """Reads and edits the text of a Pages document open at a path.

    `read(path, part)` returns the body text by section with the placeholder tags; `part` is a
    section number, or 0 for every section. `edit(path, op, args)` runs one edit: `append`
    (`text`) adds a paragraph after the last one, written into the last paragraph so it takes
    that paragraph's style; `replace` (`find`, `text`) rewrites the one paragraph holding the
    passage that matches `find` exactly; `set_body` (`text`) writes the whole body in the body
    style; `fill_placeholder` (`tag`, `text`) fills a template placeholder; `set_section`
    (`section`, `text`) writes one section's body; `set_page` (`page`, `text`) one page's body;
    `retag_placeholder` (`tag`, `new_tag`) renames a placeholder's tag; and `style` (`paragraph`,
    `font`, `size`,
    `color` as `#RRGGBB`) styles one paragraph. Every other
    paragraph keeps its text and formatting. The writes run as AppleScript, the form Pages takes
    for text.
    """

    def __init__(self, app: IWorkApp):
        self._app = app

    async def read(self, path: str, part: int) -> str:
        """Returns the body text of the document at `path`, one section or all."""
        found = json.loads(await self._app.ask(READ, path))
        sections = found["sections"]
        if part:
            if part > len(sections):
                raise ValueError(f"The document holds {len(sections)} sections.")
            text = sections[part - 1]
        elif len(sections) == 1:
            text = sections[0]
        else:
            text = "\n\n".join(
                f"[Section {number}]\n{body}" for number, body in enumerate(sections, 1)
            )
        tags = found["placeholders"]
        if tags:
            text += "\n\n[Placeholders] " + ", ".join(tags)
        return text

    async def edit(self, path: str, op: str, args: dict[str, Any]) -> str:
        """Runs one edit on the document at `path` and returns a line naming it."""
        if op in ("set_section", "set_page", "retag_placeholder", "style"):
            fields = dict(args)
            if "color" in fields:
                fields["color"] = colour(fields["color"])
            length = await self._app.ask(FORMAT, path, op, json.dumps(fields))
            return f"Pages {op} done; the body holds {length} characters."
        document_id = await self._app.ask(ID, path)
        if op in ("append", "replace"):
            place = json.loads(await self._app.ask(LOCATE, path, op, json.dumps(args)))
            target, text = str(place["n"]), place["text"]
        elif op == "set_body":
            target, text = "body", args["text"]
        else:
            target, text = f"tag:{args['tag']}", args["text"]
        length = await self._app.send(WRITE, document_id, target, text)
        return f"Pages {op} done; the body holds {length} characters."
