"""A mail is found where the last listing showed it, and a code sends only the mail previewed.

The apps' own scripts run under node over a small Mail with one account whose sent mailbox is
named Sent Items.
"""

import json
import subprocess
from datetime import datetime
from types import SimpleNamespace

import pytest

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail import MAIL
from jarvis.mac.osa_error import OsaError
from jarvis.mac.scripted_app import ScriptedApp
from jarvis.tools import SendApproval
from tests.mac.mail_tools_fake import call

MAIL_JS = r"""
const W=JSON.parse(process.argv[1]);
function msg(m,b){const f=v=>()=>v;return {id:f(m.id),exists:f(true),sender:f(m.from),
subject:f(m.subject),dateReceived:f(new Date(m.date)),dateSent:f(new Date(m.date)),
readStatus:f(false),flaggedStatus:f(false),allHeaders:f(m.headers||""),content:f("body of "+m.id),
mailAttachments:Object.defineProperties(f([]),{name:{value:f([])},fileSize:{value:f([])},
downloaded:{value:f([])}}),toRecipients:{address:f([])},ccRecipients:{address:f([])},
bccRecipients:{address:f([])},replyTo:f(""),messageSize:f(1),messageId:f("x"),
wasRepliedTo:f(false),wasForwarded:f(false),wasRedirected:f(false),
mailbox:()=>({account:()=>({name:f(b.acc)})})}}
function list(ms){const g=k=>()=>ms.map(x=>x[k]());
const l={id:g("id"),subject:g("subject"),dateReceived:g("dateReceived"),length:ms.length,
byId:i=>ms.find(x=>x.id()===i)||{exists:()=>false,id(){throw new Error("-1728")}},
whose(q){const t=(q._and||[q])[0];const s=t._or?t._or[0].subject._contains:null;
return list(s===null?ms:ms.filter(x=>x.subject().includes(s)))}};
ms.forEach((x,i)=>l[i]=x);return l}
function mbox(name,boxes){const ms=boxes.flatMap(b=>b.messages.map(m=>msg(m,b)));
return {name:()=>name,exists:()=>true,account:()=>({name:()=>boxes[0].acc}),
unreadCount:()=>ms.length,messages:list(ms)}}
const all=W.boxes;const accs=[...new Set(all.map(b=>b.acc))];
function acct(n){const bs=all.filter(b=>b.acc===n);const l=bs.map(b=>mbox(b.name,[b]));
const f=()=>l;Object.defineProperty(f,"name",{value:()=>bs.map(b=>b.name)});
bs.forEach((b,i)=>f[i]=l[i]);
Object.defineProperty(f,"length",{value:bs.length,configurable:true});
return {name:()=>n,exists:()=>bs.length>0,
mailboxes:Object.assign(f,{byName:x=>l.find(b=>b.name()===x)||{exists:()=>false}}),
get sentMailbox(){const s=bs.findIndex(b=>b.role==="sent");
return s<0?{exists:()=>false}:l[s]}}}
const rule={name:()=>"News",ruleConditions:[],markRead:()=>true};
const mail={accounts:Object.assign(()=>accs.map(acct),{byName:acct}),
inbox:mbox("All Inboxes",all.filter(b=>b.role==="inbox")),
sentMailbox:mbox("All Sent",all.filter(b=>b.role==="sent")),
rules:Object.assign([rule],{byName:()=>({exists:()=>true})}),
performMailActionWithMessages(ms){console.error("APPLIED "+ms.map(m=>m.id()).join(" "))},
delete(m){console.error("DELETED "+m.id())},
redirect(m){console.error("REDIRECTED "+m.id());return {toRecipients:{push(){}},send(){}}},
ToRecipient:x=>x,outgoingMessages:[],
reply(m){console.error("REPLIED "+m.id());return draft("Re: "+m.subject())},
forward(m){console.error("FORWARDED "+m.id());return draft("Fwd: "+m.subject())}};
function draft(s){const o={subject:()=>s,toRecipients:{push(){}}};
mail.outgoingMessages.push(o);return o}
const Application=()=>mail;
"""
ACTS = ("DELETED", "REDIRECTED", "REPLIED", "FORWARDED", "APPLIED")


class NodeMail:
    """Runs each Mail script under node over `boxes`; `acted` lists what Mail was told to do."""

    def __init__(self, boxes: list[dict]):
        self.boxes, self.acted = boxes, []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Runs the script over the fake Mail."""
        if "running()" in script:
            return "true"
        if "System Events" in script:
            return "501\tcom.apple.Terminal"
        code = MAIL_JS + script + "\nprocess.stdout.write(run(JSON.parse(process.argv[2])));"
        done = subprocess.run(
            ["node", "-e", code, json.dumps({"boxes": self.boxes}), json.dumps(args)],
            capture_output=True,
            text=True,
        )
        if done.returncode:
            line = next(x for x in done.stderr.splitlines() if "Error:" in x)
            raise OsaError(f"execution error: {line} (-2700)", 1)
        self.acted += [x for x in done.stderr.splitlines() if x.startswith(ACTS)]
        return done.stdout


class Running:
    """An app that runs."""

    async def running(self, bundle: str) -> bool:
        """The app runs."""
        return True

    async def ensure(self, bundle: str) -> bool:
        """Nothing to start."""
        return True


def message(n: int, subject: str = "Lab", headers: str = "") -> dict:
    return {
        "id": n,
        "from": "Maya <maya@example.com>",
        "subject": subject,
        "date": "2026-11-14T08:30:00Z",
        "headers": headers,
    }


@pytest.fixture
def boxes() -> list[dict]:
    root = message(7, "Lab", "Message-ID: <a@x>\n")
    answer = message(8, "Re: Lab", "Message-ID: <b@x>\nIn-Reply-To: <a@x>\n")
    return [
        {"acc": "Work", "name": "INBOX", "role": "inbox", "messages": [root]},
        {"acc": "Work", "name": "Sent Items", "role": "sent", "messages": [answer]},
        {"acc": "Work", "name": "Archive", "role": "", "messages": [message(9, "Contract")]},
    ]


@pytest.fixture
def mail(boxes):
    """Returns the Mail tools over `boxes` and the node Mail under them."""
    runner = NodeMail(boxes)
    app = ScriptedApp("Mail", "com.apple.mail", runner, Running(), FocusKeeper(runner))
    context = SimpleNamespace(
        app=lambda name, bundle: app,
        approval=SendApproval(),
        local=datetime.fromtimestamp,
        writable=lambda path: None,
        readable=lambda path: None,
        typer=None,
    )
    return MAIL.tools(context), runner


ARCHIVE = {"account": "Work", "mailbox": "Archive"}


async def test_his_answer_listed_in_a_thread_is_read(mail):
    tools, _ = mail
    assert "id:8 Work/sent" in await call(tools, "mail_thread", {"message_id": 7})
    assert "body of 8" in await call(tools, "mail_read", {"message_id": 8})


async def test_a_sent_mail_read_before_its_thread_is_read_after_it(mail):
    tools, _ = mail
    await call(tools, "mail_list", {"mailbox": "sent"})
    assert "body of 8" in await call(tools, "mail_read", {"message_id": 8})
    await call(tools, "mail_thread", {"message_id": 8})
    assert "body of 8" in await call(tools, "mail_read", {"message_id": 8})


async def test_a_mail_the_search_listed_in_the_archive_is_read(mail):
    tools, _ = mail
    listing = await call(tools, "mail_search", {"query": "Contract", **ARCHIVE})
    assert "id:9 Work/Archive" in listing
    assert "body of 9" in await call(tools, "mail_read", {"message_id": 9})


@pytest.mark.parametrize(
    ("lister", "args"), [("mail_unread", {}), ("mail_search", {"query": "Contract"})]
)
async def test_the_last_listing_says_where_a_mail_is(mail, boxes, lister, args):
    tools, runner = mail
    await call(tools, "mail_list", ARCHIVE)
    boxes[0]["messages"].append(boxes[2]["messages"].pop())
    assert "id:9" in await call(tools, lister, args)
    await call(tools, "mail_delete", {"message_id": 9})
    assert runner.acted == ["DELETED 9"]


@pytest.mark.parametrize(
    ("args", "acted"),
    [({"reply_to": 9}, "REPLIED 9"), ({"forward_of": 9, "to": ["kim@example.com"]}, "FORWARDED 9")],
)
async def test_a_reply_or_forward_opens_to_the_mail_listed_in_the_archive(mail, args, acted):
    tools, runner = mail
    await call(tools, "mail_list", ARCHIVE)
    await call(tools, "mail_draft_open", args)
    assert runner.acted == [acted]


async def test_a_rule_runs_on_each_mail_where_it_was_listed(mail):
    tools, runner = mail
    await call(tools, "mail_list", ARCHIVE)
    await call(tools, "mail_list", {"mailbox": "inbox"})
    args = {"op": "apply_rule", "name": "News", "message_ids": [7, 9]}
    await call(tools, "mail_settings", args)
    assert runner.acted == ["APPLIED 7 9"]


async def test_a_mail_gone_from_its_listed_place_is_said_to_be_and_nothing_is_done(mail, boxes):
    tools, runner = mail
    await call(tools, "mail_list", ARCHIVE)
    boxes[2]["messages"].clear()
    reply = await call(tools, "mail_delete", {"message_id": 9})
    assert reply == "No message 9 in Work/Archive; list or search again to see where it is."
    assert runner.acted == []


async def test_a_code_redirects_only_the_message_previewed(mail, boxes):
    boxes[0]["messages"] = [message(7, "Invoice"), message(17, "Invoice")]
    tools, runner = mail
    args = {"message_id": 7, "to": ["kim@example.com"]}
    code = (await call(tools, "mail_redirect", args)).split("Code: ")[1][:6]
    reply = await call(tools, "mail_redirect", {**args, "message_id": 17, "confirm": code})
    assert "differs" in reply and runner.acted == []
