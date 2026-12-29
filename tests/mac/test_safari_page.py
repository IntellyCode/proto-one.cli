import json
import shutil
import subprocess

import pytest

from jarvis.mac.safari.safari_page import CLICK, PRELUDE, SCROLL, SafariPage

PAGE_STUB = """const log=[];globalThis.location={host:"www.linkedin.com"};
function el(tag,attrs,editable){return {tagName:tag,isContentEditable:editable,value:"",
innerText:"",type:"",name:"",id:"",form:null,getAttribute:k=>attrs[k]??null,
closest:()=>null,focus(){log.push("focus")},dispatchEvent(ev){log.push(ev.type)}};}
const target=%s;
globalThis.document={querySelectorAll:()=>[target],
getSelection:()=>({selectAllChildren(n){log.push(n===target?"select":"select other")}}),
execCommand(command,ui,text){log.push(command+":"+text);return true;}};
const answer=JSON.parse(%s);
console.log(JSON.stringify({log:log,value:target.value,tag:answer.tag}));"""
CLICK_STUB = """const log=[];globalThis.location={host:"www.linkedin.com"};
globalThis.window={};class MouseEvent{constructor(t,o){this.type=t;Object.assign(this,o);}}
globalThis.MouseEvent=MouseEvent;globalThis.PointerEvent=class extends MouseEvent{};
const target={tagName:"A",innerText:"Message",type:"",name:"",id:"",href:"",form:null,
getAttribute:()=>null,closest:()=>null,scrollIntoView(){log.push("scroll")},
getBoundingClientRect:()=>({left:10,top:20,width:80,height:30}),
dispatchEvent(ev){log.push(`${ev.type}@${ev.clientX},${ev.clientY}:${ev.buttons}`)}};
globalThis.document={querySelectorAll:s=>s==="*"?[]:[target]};
JSON.parse(%s);console.log(JSON.stringify(log));"""
SCROLL_STUB = """globalThis.location={host:"www.linkedin.com"};globalThis.innerHeight=768;
const page={scrollHeight:768,clientHeight:768,scrollTop:0,style:"visible"};
const main={scrollHeight:2000,clientHeight:700,scrollTop:0,style:"auto",parentElement:null,
querySelectorAll:()=>[1,2,3],getBoundingClientRect:()=>({width:900,height:700}),
scrollTo(o){this.scrollTop=o.top}};
globalThis.getComputedStyle=x=>({overflowY:x.style});
globalThis.document={scrollingElement:page,body:{style:"hidden"},
querySelectorAll:s=>s==="*"?[main]:[]};
console.log(%s);"""


class FakeApp:
    """Stand-in for `SafariApp` that records page code and answers a scripted value."""

    def __init__(self, answer: str):
        self._answer = answer
        self.codes: list[tuple[str, str]] = []

    async def page(self, ref: str, code: str) -> str:
        """Records the code and returns the scripted answer."""
        self.codes.append((ref, code))
        return self._answer


async def test_the_query_reaches_the_page_as_a_json_literal():
    element = {"n": 0, "tag": "a", "text": "Next"}
    app = FakeApp(json.dumps(element))
    words = 'Next"); alert("x'
    assert await SafariPage(app).click("7:1", "a", words, 0) == element
    query = json.dumps({"selector": "a", "text": words, "n": 0})
    assert app.codes == [("7:1", f"(function(q){{{PRELUDE}{CLICK}}})({query})")]


async def test_wait_polls_the_load_state_until_complete():
    app = FakeApp("loading")
    assert await SafariPage(app).wait("7:1", 0) is False
    assert app.codes == [("7:1", "document.readyState")]
    assert await SafariPage(FakeApp("complete")).wait("7:1", 5) is True


async def fill_in_node(target: str) -> dict:
    """Runs the fill script on a stub page holding `target` and returns what the page saw."""
    app = FakeApp("null")
    await SafariPage(app).fill("7:1", "[role=textbox]", "", 0, "Hi Matthew")
    script = PAGE_STUB % (target, app.codes[0][1])
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the fill script under node")
async def test_fill_inserts_text_into_a_rich_text_box():
    seen = await fill_in_node('el("DIV",{role:"textbox",contenteditable:"true"},true)')
    assert seen == {
        "log": ["focus", "select", "insertText:Hi Matthew"],
        "value": "",
        "tag": "div",
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the fill script under node")
async def test_fill_sets_the_value_of_a_plain_input():
    seen = await fill_in_node('el("INPUT",{role:"textbox"},false)')
    assert seen == {"log": ["focus", "input", "change"], "value": "Hi Matthew", "tag": "input"}


async def test_no_matching_element_answers_none():
    assert await SafariPage(FakeApp("null")).describe("", "button", "Pay", 0) is None


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the click script under node")
async def test_click_presses_the_pointer_at_the_centre():
    app = FakeApp("null")
    await SafariPage(app).click("7:1", "a", "Message", 0)
    script = CLICK_STUB % app.codes[0][1]
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [
        "scroll",
        "pointerdown@50,35:1",
        "mousedown@50,35:1",
        "pointerup@50,35:0",
        "mouseup@50,35:0",
        "click@50,35:0",
    ]


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the scroll script under node")
def test_scroll_moves_the_main_container_of_a_page_that_holds_still():
    query = json.dumps({"to": "", "by": 500, "selector": "", "text": "", "n": 0})
    code = f"(function(q){{{PRELUDE}{SCROLL}}})({query})"
    out = subprocess.run(
        ["node", "-e", SCROLL_STUB % code], capture_output=True, text=True, check=True
    )
    assert json.loads(out.stdout) == {
        "y": 500,
        "moved": 500,
        "view": 700,
        "before": 3,
        "height": 2000,
        "links": 3,
    }


UPLOAD_STUB = """const log=[];globalThis.location={host:"form.example"};
globalThis.window=globalThis;
globalThis.File=class{constructor(parts,name,o){this.name=name;this.type=o.type;
this.size=parts.reduce((n,p)=>n+p.length,0);this.bytes=[].concat(...parts.map(p=>Array.from(p)));}};
globalThis.DataTransfer=class{constructor(){this.items={add:f=>{this.files=[f]}};}};
globalThis.DragEvent=class{constructor(t,o){this.type=t;this.dataTransfer=o.dataTransfer;
this.defaultPrevented=false;}};
globalThis.Event=class{constructor(t){this.type=t;}};
const target={tagName:%s,type:%s,files:[],innerText:"",name:"",id:"",form:null,
getAttribute:()=>null,closest:()=>null,
dispatchEvent(ev){log.push(ev.type);if(ev.type==="drop")ev.defaultPrevented=true;}};
globalThis.document={querySelectorAll:()=>[target]};
const codes=%s;const answers=codes.map(c=>eval(c));
console.log(JSON.stringify({log:log,answer:JSON.parse(answers.at(-1)),
bytes:target.files[0]&&target.files[0].bytes}));"""


async def upload_in_node(tag: str, kind: str, data: bytes) -> dict:
    """Runs the upload's page calls in order on a stub page and returns what the page saw."""
    app = FakeApp("null")
    await SafariPage(app).upload("7:1", "input", "", 0, "a.bin", "application/x-bin", data)
    codes = json.dumps([code for _, code in app.codes])
    script = UPLOAD_STUB % (json.dumps(tag), json.dumps(kind), codes)
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


async def test_upload_sends_the_bytes_in_chunks_of_whole_triples(monkeypatch):
    monkeypatch.setattr("jarvis.mac.safari.safari_page.CHUNK_BYTES", 6)
    app = FakeApp("null")
    await SafariPage(app).upload("7:1", "input", "", 0, "a.bin", "x/y", bytes(range(14)))
    assert len(app.codes) == 1 + 3 + 1
    assert all(ref == "7:1" for ref, _ in app.codes)


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the upload scripts under node")
async def test_upload_assigns_the_file_to_an_input_and_reads_it_back(monkeypatch):
    monkeypatch.setattr("jarvis.mac.safari.safari_page.CHUNK_BYTES", 6)
    seen = await upload_in_node("INPUT", "file", bytes(range(14)))
    assert seen["log"] == ["input", "change"]
    assert seen["answer"] == {"kind": "input", "files": [{"name": "a.bin", "size": 14}]}
    assert seen["bytes"] == list(range(14))


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the upload scripts under node")
async def test_upload_drops_the_file_on_any_other_element():
    seen = await upload_in_node("DIV", "", b"hello")
    assert seen["log"] == ["dragenter", "dragover", "drop"]
    assert seen["answer"] == {
        "kind": "drop",
        "files": [{"name": "a.bin", "size": 5}],
        "handled": True,
    }
