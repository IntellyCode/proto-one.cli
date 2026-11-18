import asyncio
import json
import time
from typing import Any

from jarvis.mac.safari_app import SafariApp

POLL_S = 0.25

PRELUDE = """function label(e){const v=e.type==="password"?"":(e.value||"");
return ((e.innerText||"")+" "+v+" "+(e.getAttribute("aria-label")||"")+" "+
(e.getAttribute("title")||"")+" "+(e.getAttribute("placeholder")||"")).replace(/\\s+/g," ").trim();}
function pick(q){let els=Array.from(document.querySelectorAll(q.selector));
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
LINKS = """const els=Array.from(document.querySelectorAll("a[href]"));
return JSON.stringify({host:location.host,count:els.length,
items:els.slice(0,q.limit).map(e=>({text:label(e).slice(0,160),href:e.href}))});"""
DESCRIBE = """const e=pick(q)[q.n];return JSON.stringify(e?describe(e,q.n):null);"""
CLICK = """const e=pick(q)[q.n];if(!e)return JSON.stringify(null);
e.scrollIntoView({block:"center"});e.click();return JSON.stringify(describe(e,q.n));"""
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
SCROLL = """if(q.to==="top")window.scrollTo(0,0);
else if(q.to==="bottom")window.scrollTo(0,document.documentElement.scrollHeight);
else if(q.selector){const e=pick(q)[q.n];if(!e)return JSON.stringify(null);
e.scrollIntoView({block:"center"});}else window.scrollBy(0,q.by||0);
return JSON.stringify({y:Math.round(window.scrollY),height:document.documentElement.scrollHeight,
view:window.innerHeight});"""


class SafariPage:
    """Finds, clicks, fills, submits and scrolls elements of a Safari page through JavaScript.

    `wait(ref, seconds)` polls the page's load state every `POLL_S` seconds.

    Each method runs one fixed page function of this module in the tab named `ref`, with its
    query as a JSON literal. A query picks the elements matching `selector` whose visible text,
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
        """Clicks the element picked and returns it described."""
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
        """Scrolls to the top or bottom, to the element picked, or by `by` pixels."""
        return await self._run(ref, SCROLL, to=to, by=by, selector=selector, text=text, n=n)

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
