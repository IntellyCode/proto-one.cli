import asyncio
import base64
import json
import time
from typing import Any

from jarvis.mac.safari.safari_app import SafariApp

POLL_S = 0.25
SETTLE_S = 1.5
CHUNK_BYTES = 192_000

PRELUDE = """function label(e){const v=e.type==="password"?"":(e.value||"");
return ((e.innerText||"")+" "+v+" "+(e.getAttribute("aria-label")||"")+" "+
(e.getAttribute("title")||"")+" "+(e.getAttribute("placeholder")||"")).replace(/\\s+/g," ").trim();}
function all(s){const out=[];const walk=r=>{out.push(...r.querySelectorAll(s));
r.querySelectorAll("*").forEach(e=>{if(e.shadowRoot)walk(e.shadowRoot);});};walk(document);
return out;}
function pick(q){let els=all(q.selector);
const txt=(q.text||"").toLowerCase();
if(txt)els=els.filter(e=>label(e).toLowerCase().includes(txt));return els;}
function describe(e,n){const f=e.tagName==="FORM"?e:(e.form||e.closest("form"));
return {n:n,tag:e.tagName.toLowerCase(),text:label(e).slice(0,160),href:e.href||"",
type:e.type||"",name:e.name||"",id:e.id||"",host:location.host,
submit:(e.type==="submit"||e.type==="image")&&!!f,
method:f?(f.getAttribute("method")||"get").toLowerCase():"",action:f?(f.action||""):"",
fields:f?Array.from(f.elements).filter(x=>x.name&&x.value&&x.type!=="hidden").map(x=>x.name):[]};}
"""
FIND = """const els=pick(q);return JSON.stringify({host:location.host,count:els.length,
items:els.slice(0,q.limit).map((e,i)=>describe(e,i))});"""
LINKS = """const els=all("a[href]");
return JSON.stringify({host:location.host,count:els.length,
items:els.slice(0,q.limit).map(e=>({text:label(e).slice(0,160),href:e.href}))});"""
DESCRIBE = """const e=pick(q)[q.n];return JSON.stringify(e?describe(e,q.n):null);"""
CLICK = """const e=pick(q)[q.n];if(!e)return JSON.stringify(null);
e.scrollIntoView({block:"center"});const r=e.getBoundingClientRect();
const at={bubbles:true,cancelable:true,composed:true,view:window,button:0,
clientX:r.left+r.width/2,clientY:r.top+r.height/2,pointerType:"mouse",isPrimary:true};
for(const t of ["pointerdown","mousedown","pointerup","mouseup","click"]){
const Kind=t.startsWith("pointer")?PointerEvent:MouseEvent;
e.dispatchEvent(new Kind(t,{...at,buttons:t.endsWith("down")?1:0}));}
return JSON.stringify(describe(e,q.n));"""
FILL = """const e=pick(q)[q.n];if(!e)return JSON.stringify(null);e.focus();
if(e.isContentEditable||(e.getAttribute("role")==="textbox"&&
!/^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName))){document.getSelection().selectAllChildren(e);
document.execCommand("insertText",false,q.value);}
else{const d=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),"value");
if(d&&d.set)d.set.call(e,q.value);else e.value=q.value;
e.dispatchEvent(new Event("input",{bubbles:true}));
e.dispatchEvent(new Event("change",{bubbles:true}));}
return JSON.stringify(describe(e,q.n));"""
SUBMIT = """const e=pick(q)[q.n];if(!e)return JSON.stringify(null);const d=describe(e,q.n);
const f=e.tagName==="FORM"?e:(e.form||e.closest("form"));
if(e.tagName!=="FORM"&&(e.type==="submit"||e.type==="image"))e.click();
else if(f){if(f.requestSubmit)f.requestSubmit();else f.submit();}else e.click();
return JSON.stringify(d);"""
SCROLLER = """function scrolls(x){return x.scrollHeight>x.clientHeight+1&&
/(auto|scroll|overlay)/.test(getComputedStyle(x).overflowY);}
function scroller(e){for(let x=e;x;x=x.parentElement||x.getRootNode().host||null)
if(scrolls(x))return x;const d=document.scrollingElement;
if(d.scrollHeight>innerHeight+1&&getComputedStyle(document.body).overflowY!=="hidden")return d;
let best=d,area=0;for(const x of all("*"))if(scrolls(x)){const r=x.getBoundingClientRect();
if(r.width*r.height>area){area=r.width*r.height;best=x;}}return best;}
function size(c){return {height:c.scrollHeight,links:c.querySelectorAll("a[href]").length};}
"""
SCROLL = (
    SCROLLER
    + """const e=q.selector?pick(q)[q.n]:null;if(q.selector&&!e)return JSON.stringify(null);
const c=scroller(e&&e.parentElement);const from=c.scrollTop;const before=size(c).links;
if(e)e.scrollIntoView({block:"center"});
else c.scrollTo({top:q.to==="top"?0:q.to==="bottom"?c.scrollHeight:from+(q.by||0),
behavior:"instant"});
return JSON.stringify({y:Math.round(c.scrollTop),moved:Math.round(c.scrollTop-from),
view:c.clientHeight,before:before,...size(c)});"""
)
MEASURE = (
    SCROLLER
    + """const e=q.selector?pick(q)[q.n]:null;
return JSON.stringify(size(scroller(e&&e.parentElement)));"""
)
BEGIN = """window.__jvUpload={name:q.name,type:q.type,parts:[]};return JSON.stringify(true);"""
CHUNK = """window.__jvUpload.parts.push(q.data);
return JSON.stringify(window.__jvUpload.parts.length);"""
ATTACH = """const u=window.__jvUpload;delete window.__jvUpload;
const e=pick(q)[q.n];if(!e)return JSON.stringify(null);
const parts=u.parts.map(p=>{const b=atob(p);const a=new Uint8Array(b.length);
for(let i=0;i<b.length;i++)a[i]=b.charCodeAt(i);return a;});
const file=new File(parts,u.name,{type:u.type});
const dt=new DataTransfer();dt.items.add(file);
if(e.tagName==="INPUT"&&e.type==="file"){e.files=dt.files;
e.dispatchEvent(new Event("input",{bubbles:true}));
e.dispatchEvent(new Event("change",{bubbles:true}));
const files=Array.from(e.files).map(f=>({name:f.name,size:f.size}));
return JSON.stringify({kind:"input",files:files});}
let handled=false;
for(const t of ["dragenter","dragover","drop"]){
const ev=new DragEvent(t,{bubbles:true,cancelable:true,composed:true,dataTransfer:dt});
e.dispatchEvent(ev);handled=ev.defaultPrevented;}
return JSON.stringify({kind:"drop",files:[{name:file.name,size:file.size}],handled:handled});"""


class SafariPage:
    """Finds, clicks, fills, submits, scrolls and uploads to elements of a Safari page.

    Every method runs page JavaScript.

    `wait(ref, seconds)` polls the page's load state every `POLL_S` seconds.

    Each method runs one fixed page function of this module in the tab named `ref`, with its
    query as a JSON literal. A query picks the elements matching `selector`, in the document and
    in every open shadow root, whose visible text,
    value, label, title or placeholder holds `text`, and `n` counts among them from 0; password
    values stay out of every answer. Each method returns the page function's JSON answer, None
    when no element matches.
    """

    def __init__(self, app: SafariApp):
        self._app = app

    async def find(self, ref: str, selector: str, text: str, limit: int) -> dict[str, Any]:
        """Returns the page's host, the count of matches and the first `limit` described."""
        return await self._run(ref, FIND, selector=selector, text=text, limit=limit)

    async def links(self, ref: str, limit: int) -> dict[str, Any]:
        """Returns the page's host, the count of its links and the first `limit` of them."""
        return await self._run(ref, LINKS, limit=limit)

    async def describe(self, ref: str, selector: str, text: str, n: int) -> dict[str, Any] | None:
        """Returns the element picked: its tag, text, link, type, name, id and form."""
        return await self._run(ref, DESCRIBE, selector=selector, text=text, n=n)

    async def click(self, ref: str, selector: str, text: str, n: int) -> dict[str, Any] | None:
        """Clicks the element picked and returns it described.

        The element scrolls into view and receives pointerdown, mousedown, pointerup, mouseup
        and click at its centre.
        """
        return await self._run(ref, CLICK, selector=selector, text=text, n=n)

    async def fill(
        self, ref: str, selector: str, text: str, n: int, value: str
    ) -> dict[str, Any] | None:
        """Puts `value` into the field picked.

        A rich-text box, contenteditable or of role `textbox`, has its contents selected and
        replaced through `document.execCommand("insertText")`, which fires the editor's input
        events; any other field takes `value` through its value setter, with input and change
        events.
        """
        return await self._run(ref, FILL, selector=selector, text=text, n=n, value=value)

    async def submit(self, ref: str, selector: str, text: str, n: int) -> dict[str, Any] | None:
        """Submits the form picked, or the form of the control picked."""
        return await self._run(ref, SUBMIT, selector=selector, text=text, n=n)

    async def scroll(
        self, ref: str, to: str, by: int, selector: str, text: str, n: int
    ) -> dict[str, Any] | None:
        """Scrolls a container to its top or bottom, to the element picked, or by `by` pixels.

        The container is the element's nearest scrollable ancestor, else the page when it
        scrolls, else the page's largest scrollable element. Returns its scroll position `y`, the
        pixels `moved`, its `view` and `height`, and its count of `links`, read again every
        `POLL_S` seconds for up to `SETTLE_S` seconds until more links load; `before` is the
        count before the scroll.
        """
        query = {"to": to, "by": by, "selector": selector, "text": text, "n": n}
        place = await self._run(ref, SCROLL, **query)
        if place is None:
            return None
        end = time.monotonic() + SETTLE_S
        while place["links"] <= place["before"] and time.monotonic() < end:
            await asyncio.sleep(POLL_S)
            place |= await self._run(ref, MEASURE, **query)
        return place

    async def upload(
        self, ref: str, selector: str, text: str, n: int, name: str, mime: str, data: bytes
    ) -> dict[str, Any] | None:
        """Gives the page the file `name` holding `data` through the element picked.

        The bytes travel in base64 chunks of `CHUNK_BYTES` bytes, each in one `do JavaScript`
        call, into a buffer of the page; the last call assembles a `File` of type `mime`, puts
        it in a `DataTransfer` and, for an `input[type=file]`, assigns `files` and dispatches
        input and change, for any other element dispatches dragenter, dragover and drop on it.
        Returns `kind` (`input` or `drop`) and `files`, the name and size of each file the
        input holds after the assignment, with `handled` for a drop, true when the page
        cancelled the drop event; None when no element matches.
        """
        await self._run(ref, BEGIN, name=name, type=mime)
        for start in range(0, len(data), CHUNK_BYTES):
            chunk = base64.b64encode(data[start : start + CHUNK_BYTES]).decode()
            await self._run(ref, CHUNK, data=chunk)
        return await self._run(ref, ATTACH, selector=selector, text=text, n=n)

    async def wait(self, ref: str, seconds: float) -> bool:
        """Reads the page's `document.readyState` until it is `complete` or `seconds` pass.

        Returns whether the page is complete.
        """
        end = time.monotonic() + seconds
        while True:
            if await self._app.page(ref, "document.readyState") == "complete":
                return True
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(POLL_S)

    async def _run(self, ref: str, body: str, **query: Any) -> Any:
        code = f"(function(q){{{PRELUDE}{body}}})({json.dumps(query)})"
        return json.loads(await self._app.page(ref, code) or "null")
