"""Every argument of a Mail and a Safari tool, given, left out and emptied, down to the script.

`mail_safari_fields.json` holds, for each case of `CASES`, the scripts that ran with their values,
whether the owner's front app holds the front afterwards, and the replies.
"""

import io
import json
import os
import plistlib
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac import Mac
from jarvis.mac.osa_runner import OsaRunner
from jarvis.tools import Toolset, send_approval
from tests.mac.case_table import check, check_rows
from tests.rig.permission import invoke

EXPECTED = Path(__file__).with_name("mail_safari_fields.json")
TERMINAL = "501\tcom.apple.Terminal"
CODE = "c0de00"

# One marker per script, the first that its text holds naming it.
SCRIPTS = {
    "mail.mailboxes": 'one("",mail.inbox)',
    "mail.accounts": "emailAddresses:acc.emailAddresses()",
    "mail.signatures": 'const list=Application("com.apple.mail").signatures',
    "mail.addresses": ".accounts.emailAddresses()",
    "mail.list": "const want=parseInt(a[2]);const skip",
    "mail.unread": "const n=Math.min(msgs.length,want)",
    "mail.count": "return String(box(mail",
    "mail.body": "const out={content:m.content()",
    "mail.header": "received_by:by",
    "mail.search": "_greaterThan:since",
    "mail.inboxes": 'name.toLowerCase()==="inbox"',
    "mail.subjects": "function stem(s)",
    "mail.headers_many": "skipped++",
    "mail.headers": "account:owner,headers",
    "mail.mark": "m.readStatus=(a[3]",
    "mail.is_trash": "let kids=[]",
    "mail.move": "mail.move(m,{to:toBox",
    "mail.copy": "mail.duplicate(m,",
    "mail.move_mailbox": "mail.move(box(mail",
    "mail.redirect": "mail.redirect(m",
    "mail.send_draft": "draft(mail,a[0],a[1]).send()",
    "mail.trash": "mail.delete(message(mail",
    "mail.delete_mailbox": "mail.delete(b)",
    "mail.draft": "attachments:m.content.attachments.length",
    "mail.save_draft": "JSON.stringify({id:id,open:false})",
    "mail.discard_draft": "if(a[2]){const saved=savedDraft",
    "mail.delete_draft": "mail.delete(savedDraft(mail,parseInt(a[0])))",
    "mail.drafts": "const open=[];const all=mail.outgoingMessages()",
    "mail.check_draft": 'draft(mail,a[0],a[1]);return "ok"',
    "mail.open_draft": "const at=twin(mail,a[3])",
    "mail.open_reply": "mail.reply(m,",
    "mail.open_forward": "mail.forward(m,",
    "mail.focus_body": "AXFocusedWindow",
    "mail.attachment_names": "mailAttachments.name())}",
    "mail.save_attachments": "mail.save(files[i]",
    "mail.check": "mail.checkForNewMail()",
    "mail.add_mailbox": "acc.mailboxes.push",
    "mail.rename_mailbox": ".name=a[2]",
    "mail.import_mailbox": "importMailMailbox",
    "mail.settings_list": 'if(a[0]==="rules")',
    "mail.settings_read": "read(target(mail,a[1],a[0])",
    "mail.settings_save": 'if(a[3]==="new")',
    "mail.settings_delete": "mail.delete(target(",
    "mail.apply_rule": "performMailActionWithMessages",
    "safari.tabs": "for(const w of s.windows()){let names",
    "safari.text": "r.text=t.text()",
    "safari.source": "r.text=t.source()",
    "safari.show": "w.currentTab=t",
    "safari.move": "s.move(t,",
    "safari.close_window": "w.close()",
    "safari.reading_list": "addReadingListItem",
    "safari.search": "searchTheWeb",
    "safari.email": "emailContents",
    "safari.page": "doJavaScript",
    "safari.navigate": "t.url=a[2]",
    "safari.close": "t.close()",
    "safari.raise": "w.index=1;s.activate()",
    "safari.open": "s.Document(",
    "show": "to activate",
    "safari.tab": "const [w,t]=where(s,a);return JSON.stringify(info(w,t))}",
}
PAGES = {
    "find": "items:els.slice(0,q.limit).map((e,i)",
    "links": 'const els=all("a[href]")',
    "scroll": "c.scrollTo",
    "measure": "return JSON.stringify(size(scroller",
    "click": "pointerdown",
    "fill": 'execCommand("insertText"',
    "submit": "requestSubmit",
    "upload_begin": "window.__jvUpload={",
    "upload_chunk": "__jvUpload.parts.push",
    "upload_attach": "new DataTransfer",
    "describe": "return JSON.stringify(e?describe(e,q.n):null)",
}

HEADER = {
    "id": 7,
    "from": "Maya <maya@example.com>",
    "subject": "Quarterly plan",
    "date": "2026-11-14T09:30:00.000Z",
    "read": False,
    "flagged": True,
}
TAB = {"window": 7, "tab": 2, "title": "Shop", "url": "https://shop.example.org/", "current": True}
DRAFT_COPY = {
    "id": 12,
    "sender": "maya@example.org",
    "subject": "Lab",
    "body": "See you at noon.",
    "to": ["kim@example.com"],
    "cc": [],
    "bcc": [],
    "attachments": 0,
}
RULE = {
    "name": "News",
    "enabled": True,
    "allConditionsMustBeMet": False,
    "markRead": True,
    "conditions": [
        {"ruleType": "from header", "qualifier": "does contain value", "expression": "news"}
    ],
}
ANSWERS = {
    "mail.mailboxes": [{"account": "work", "name": "Archive", "unread": 1200}],
    "mail.accounts": [
        {
            "name": "work",
            "emailAddresses": ["maya@example.org"],
            "mailboxes": [{"name": "Inbox", "unreadCount": 3}],
        }
    ],
    "mail.signatures": ["Office"],
    "mail.addresses": [["maya@example.org"]],
    "mail.list": {"total": 30, "items": [HEADER]},
    "mail.unread": [HEADER],
    "mail.count": 3,
    "mail.body": {
        "content": "Here is the plan.",
        "attachments": [{"name": "plan.pdf", "size": 4096, "downloaded": True}],
        "to": ["kim@example.com"],
        "cc": [],
        "bcc": [],
        "reply_to": "",
        "sent": "2026-11-14T09:00:00.000Z",
        "size": 900,
        "message_id": "a@example.com",
        "replied": False,
        "forwarded": False,
        "redirected": False,
    },
    "mail.header": {**HEADER, "received_by": "work"},
    "mail.search": [{**HEADER, "account": "work", "mailbox": "INBOX"}],
    "mail.inboxes": [["work", "INBOX"]],
    "mail.headers": {**HEADER, "account": "work", "headers": "Message-ID: <a@example.com>\n"},
    "mail.subjects": [],
    "mail.headers_many": {"items": [], "skipped": 0},
    "mail.is_trash": "false",
    "mail.draft": DRAFT_COPY,
    "mail.save_draft": {"id": 12, "open": False},
    "mail.discard_draft": {"open": False},
    "mail.drafts": {"open": [], "saved": []},
    "mail.open_draft": {"draft": 3, "subject": "Lab"},
    "mail.open_reply": {"draft": 3, "subject": "Re: Lab"},
    "mail.open_forward": {"draft": 3, "subject": "Fwd: Lab"},
    "mail.attachment_names": ["plan.pdf"],
    "mail.settings_list": [RULE],
    "mail.settings_read": {"fetchInterval": 5},
    "safari.tabs": [TAB],
    "safari.tab": TAB,
    "safari.text": {**TAB, "text": "Basket " * 4},
    "safari.source": {**TAB, "text": "<html>Basket</html>"},
    "safari.show": TAB,
    "safari.move": {**TAB, "window": 9, "tab": 1},
    "safari.search": TAB,
    "safari.navigate": TAB,
    "safari.open": {"window": 7, "tab": 2, "url": "https://shop.example.org/"},
}

SETTINGS = {
    "signatures": [{"name": "Office", "content": "Maya"}],
    "ldapServers": [{"name": "L", "hostName": "example.org"}],
}

ELEMENT = {
    "n": 0,
    "tag": "a",
    "text": "Next",
    "href": "https://shop.example.org/2",
    "type": "",
    "name": "",
    "id": "next",
    "host": "shop.example.org",
    "submit": False,
    "method": "",
    "action": "",
    "fields": [],
}
BUTTON = {
    **ELEMENT,
    "tag": "button",
    "text": "Pay",
    "href": "",
    "type": "submit",
    "submit": True,
    "method": "post",
    "action": "https://shop.example.org/pay",
    "fields": ["card"],
}


class World:
    """The Mac as the two apps' scripts see it: canned answers, the calls and the front."""

    def __init__(self):
        self.calls: list[list] = []
        self.front = TERMINAL
        self.element = ELEMENT
        # Answers one case gives in place of the standard ones, by script label.
        self.answers: dict = {}

    async def run(self, *command: str) -> str:
        """Answers one command."""
        if command[0] == "open":
            return ""
        script = command[command.index("-e") + 1]
        args = list(command[command.index("--") + 1 :])
        if ".running()" in script and "com.apple" not in script:
            return "true"
        if "frontmost:true" in script:
            return self.front
        if "unixId:parseInt" in script:
            self.front = TERMINAL
            return "ok"
        label = next(name for name, marker in SCRIPTS.items() if marker in script)
        app = "com.apple.mail" if label.startswith("mail.") else "com.apple.Safari"
        if label == "show":
            app = args[0]
        self.front = f"9\t{app}"
        if label == "safari.page":
            return self.page(args)
        if label == "mail.is_trash":
            self.calls.append([label, args[0], args[1], args[-1]])
        else:
            self.calls.append([label, *args])
        answer = ANSWERS.get(label, "ok")
        if label == "mail.settings_list":
            answer = SETTINGS.get(args[0], answer)
        answer = self.answers.get(label, answer)
        return answer if isinstance(answer, str) else json.dumps(answer)

    def page(self, args: list[str]) -> str:
        """Answers one page script, recorded by its function and query."""
        window, tab, code = args
        if not code.startswith("(function(q){"):
            self.calls.append(["page", window, tab, code])
            return "complete" if code == "document.readyState" else "3"
        kind = next(name for name, marker in PAGES.items() if marker in code)
        query = json.loads(code[code.rindex("})(") + 3 : -1])
        self.calls.append(["page." + kind, window, tab, query])
        found = {"host": "shop.example.org", "count": 1}
        answers = {
            "find": {**found, "items": [self.element]},
            "links": {**found, "items": [self.element]},
            "scroll": {
                "y": 700,
                "moved": 700,
                "view": 700,
                "height": 2000,
                "before": 1,
                "links": 3,
            },
            "upload_begin": True,
            "upload_chunk": 1,
            "upload_attach": {"kind": "input", "files": [{"name": "a.txt", "size": 5}]},
        }
        return json.dumps(self.answers.get("page." + kind, answers.get(kind, self.element)))


def call(tool: str, /, **args):
    return (tool, args)


def each(tool: str, base: dict, fields: dict) -> list:
    """The tool with its base arguments, then with each value of each field in turn."""
    cases = [[call(tool, **base)]]
    cases += [
        [call(tool, **{**base, field: value})]
        for field, values in fields.items()
        for value in values
    ]
    return cases


def without(tool: str, base: dict) -> list:
    """The tool with each of its base arguments left out."""
    return [[call(tool, **{k: v for k, v in base.items() if k != field})] for field in base]


ADDRESS = {"account": ["work", ""], "mailbox": ["Archive", ""]}
LISTED = call("mail_list", account="work", mailbox="Archive")
THE_DRAFT = {"draft": 1, "subject": "Lab"}
ID = {"message_id": 7}
MOVE = {"message_id": 7, "to_mailbox": "Later"}
CONDITION = {"rule_type": "from header", "qualifier": "does contain value", "expression": "x"}
PICK = {
    "tab": ["7:2", "", "nonsense"],
    "selector": ["a.more", ""],
    "text": ["Next", ""],
    "n": [1, 0, 1.0],
}

CASES = [
    [call("mail_accounts")],
    [call("mail_mailboxes")],
    *each(
        "mail_list",
        {},
        {
            **ADDRESS,
            "n": [3, 3.0, 0, 201],
            "offset": [5, 0],
            "unread_only": [True, False],
            "flagged_only": [True, False],
        },
    ),
    *each("mail_unread", {}, {**ADDRESS, "n": [3, 0]}),
    *each(
        "mail_search",
        {"query": "plan"},
        {**ADDRESS, "n": [3, 0], "days": [3, 0], "unread_only": [True, False], "query": [""]},
    ),
    *without("mail_search", {"query": "plan"}),
    *each("mail_thread", ID, ADDRESS),
    *without("mail_thread", ID),
    *each(
        "mail_read",
        ID,
        {
            **ADDRESS,
            "headers": [True, False],
            "source": [True],
            "show": [True, False],
            "save_attachments_to": ["<tmp>", "", "relative", "<tmp>/a.txt"],
        },
    ),
    [LISTED, call("mail_read", **ID)],
    [LISTED, call("mail_read", **ID, mailbox="")],
    *each(
        "mail_mark",
        ID,
        {
            **ADDRESS,
            "read": [True, False],
            "flagged": [True, False],
            "flag_color": ["red", "pink", ""],
            "junk": [True, False],
            "color": ["none", "blue"],
        },
    ),
    [LISTED, call("mail_mark", **ID, read=True)],
    [LISTED, call("mail_mark", **ID, read=True, account="other")],
    *each("mail_move", MOVE, {**ADDRESS, "to_account": ["work", ""], "to_mailbox": ["", "Bin"]}),
    *without("mail_move", MOVE),
    [LISTED, call("mail_move", **MOVE)],
    *each("mail_copy", MOVE, {**ADDRESS, "to_account": ["work", ""], "to_mailbox": [""]}),
    [LISTED, call("mail_copy", **MOVE)],
    [LISTED, call("mail_delete", **ID)],
    [LISTED, call("mail_thread", **ID)],
    [LISTED, call("mail_redirect", **ID, to=["bo@example.com"])],
    *each("mail_check", {}, {"account": ["work", ""], "sync": [True, False]}),
    [call("mail_check", account="work", sync=True)],
    *[
        [call("mail_mailbox_add", **args)]
        for args in (
            {},
            {"account": "work", "name": "Later"},
            {"account": "", "name": ""},
            {"op": "add", "account": "work"},
            {"op": "rename", "account": "work", "name": "A", "new_name": "B"},
            {"op": "rename", "account": "work"},
            {"op": "move", "account": "work", "name": "A", "to_mailbox": "B"},
            {"op": "move", "account": "work", "name": "A", "to_mailbox": "B", "to_account": "c"},
            {"op": "import", "path": "<tmp>/a.txt"},
            {"op": "import", "path": "relative"},
            {"op": "import", "path": "<tmp>/none"},
            {"op": "import", "path": ""},
            {"op": "import"},
            {"op": "drop"},
        )
    ],
    *each("mail_delete", ID, ADDRESS),
    *each("mail_mailbox_delete", {"account": "work", "name": "Later"}, {"name": [""]}),
    *without("mail_mailbox_delete", {"account": "work", "name": "Later"}),
    *each("mail_redirect", {**ID, "to": ["bo@example.com"]}, {**ADDRESS, "to": [[]]}),
    *without("mail_redirect", {**ID, "to": ["bo@example.com"]}),
    [
        call("mail_redirect", **ID, to=["bo@example.com"]),
        call("mail_redirect", **ID, to=["bo@example.com"], confirm=CODE),
    ],
    [
        call("mail_redirect", **ID, to=["bo@example.com"]),
        call("mail_redirect", **ID, to=["x@example.com"], confirm=CODE),
    ],
    [call("mail_redirect", **ID, to=["bo@example.com"], confirm="")],
    *each("mail_send", THE_DRAFT, {"previous": [9, 0], "confirm": ["", "000000"]}),
    *without("mail_send", THE_DRAFT),
    [call("mail_send")],
    [call("mail_send", **THE_DRAFT), call("mail_send", **THE_DRAFT, previous=12, confirm=CODE)],
    [call("mail_send", **THE_DRAFT), call("mail_send", draft=2, subject="Lab", confirm=CODE)],
    [call("mail_draft_open", subject="Lab")],
    *each(
        "mail_draft_open",
        {"subject": "Lab"},
        {
            "to": [["kim@example.com"], []],
            "cc": [["kim@example.com"], []],
            "bcc": [["kim@example.com"], []],
            "from": ["maya@example.org", ""],
            "attachments": [["<tmp>/a.txt"], [], ["relative"], ["<tmp>"], ["<tmp>/closed"]],
            "signature": ["Office", ""],
            "subject": [""],
            "reply_to": [7, 0],
            "reply_all": [True],
            "forward_of": [7],
            "account": ["work"],
            "mailbox": ["Archive"],
        },
    ),
    *without("mail_draft_open", {"subject": "Lab"}),
    *each("mail_draft_open", {"reply_to": 7}, {**ADDRESS, "reply_all": [True, False]}),
    *each("mail_draft_open", {"forward_of": 7}, {**ADDRESS, "to": [["kim@example.com"], []]}),
    [LISTED, call("mail_draft_open", reply_to=7)],
    *each("mail_draft_text", {**THE_DRAFT, "body": "Hello."}, {"body": [""], "subject": [""]}),
    *without("mail_draft_text", {**THE_DRAFT, "body": "Hello."}),
    *each("mail_draft_save", THE_DRAFT, {}),
    *without("mail_draft_save", THE_DRAFT),
    *each("mail_draft_discard", THE_DRAFT, {"message_id": [12, 0]}),
    *without("mail_draft_discard", THE_DRAFT),
    [call("mail_drafts")],
    [call("mail_draft_delete", message_id=12)],
    [call("mail_draft_delete")],
    *[
        [call("mail_settings", **args)]
        for args in (
            {"op": "rules"},
            {"op": "rule_add", "name": "N", "conditions": [CONDITION]},
            {"op": "rule_add", "name": "N", "conditions": []},
            {
                "op": "rule_add",
                "name": "N",
                "conditions": [CONDITION],
                "props": {"delete_message": True},
            },
            {"op": "rule_add", "name": "N"},
            {"op": "rule_edit", "name": "News"},
            {"op": "rule_edit", "name": "News", "conditions": [], "props": {}},
            {"op": "rule_edit", "name": "News", "props": {"mark_read": False}},
            {"op": "rule_edit", "name": "News", "props": {"colour": "red"}},
            {"op": "rule_edit", "name": "News", "conditions": [{"word": "x"}]},
            {"op": "rule_edit", "name": "Gone"},
            {"op": "rule_delete", "name": "News"},
            {"op": "rule_delete", "name": ""},
            {"op": "apply_rule", "name": "News", "message_ids": [7, 8]},
            {
                "op": "apply_rule",
                "name": "News",
                "message_ids": [7.0],
                "account": "work",
                "mailbox": "Archive",
            },
            {"op": "apply_rule", "name": "News", "message_ids": [], "account": "", "mailbox": ""},
            {"op": "apply_rule", "name": "News"},
            {"op": "signatures"},
            {"op": "signature_add", "name": "S", "props": {"content": "M"}},
            {"op": "signature_edit", "name": "S", "props": {}},
            {"op": "signature_delete", "name": "S"},
            {"op": "account", "name": "work"},
            {"op": "account", "name": "work", "props": {"full_name": "M"}},
            {"op": "account", "name": "work", "props": {"enabled": False}},
            {"op": "account", "name": "work", "props": {}},
            {"op": "ldap"},
            {"op": "ldap", "name": "L", "props": {"port": 389}},
            {"op": "ldap_add", "name": "L"},
            {"op": "ldap_delete", "name": "L"},
            {"op": "prefs"},
            {"op": "prefs", "props": {"fetch_interval": 5}},
            {"op": "nothing"},
            {},
        )
    ],
    [call("safari_tabs")],
    *each(
        "safari_read",
        {},
        {
            "tab": ["7:2", ""],
            "max_chars": [8, 0],
            "source": [True, False],
            "save_to": ["<tmp>/page.html", "", "<tmp>/page.txt", "relative.html"],
        },
    ),
    *each("safari_find", {}, {**PICK, "limit": [3, 0]}),
    *each("safari_links", {}, {"tab": ["7:2"], "limit": [3]}),
    *each("safari_bookmarks", {}, {"query": ["Docs", "", "none"], "limit": [1]}),
    *[
        [call("safari_open", **args)]
        for args in (
            {},
            {"url": "https://shop.example.org/"},
            {"url": "file:///etc/hosts"},
            {"url": ""},
            {"url": "https://shop.example.org/", "wait": 1},
            {"url": "https://shop.example.org/", "wait": 0},
            {"search": "shoes"},
            {"search": "", "url": "https://shop.example.org/"},
            {"path": "<tmp>/a.html"},
            {"path": "<tmp>/a.txt"},
            {"path": "relative.html"},
            {"path": "<tmp>/closed.html"},
            {"path": ""},
            {"url": "https://shop.example.org/", "to": "tab"},
            {"url": "https://shop.example.org/", "to": "reading_list"},
            {"url": "https://shop.example.org/", "to": "reading_list", "title": "T"},
            {"url": "https://shop.example.org/", "to": "reading_list", "preview": "P"},
            {"to": "reading_list"},
            {"to": "mail"},
            {"to": "mail", "tab": "7:2"},
        )
    ],
    *each(
        "safari_navigate",
        {"tab": "7:2"},
        {
            "url": ["https://shop.example.org/", "", "ftp://x"],
            "show": [True, False],
            "to_window": [9, 0],
            "wait": [1],
            "tab": [""],
        },
    ),
    *without("safari_navigate", {"tab": "7:2"}),
    *each("safari_scroll", {}, {**PICK, "to": ["top", "bottom", ""], "by": [40, -40, 0]}),
    *each("safari_click", {}, PICK),
    *each("safari_fill", {"value": "Maya"}, {**PICK, "value": [""]}),
    *without("safari_fill", {"value": "Maya"}),
    *each("safari_submit", {}, PICK),
    [call("safari_click", confirm="")],
    *each(
        "safari_upload",
        {"path": "<tmp>/a.txt"},
        {**PICK, "path": ["<tmp>", "relative", "", "<tmp>/closed", "<tmp>/none"]},
    ),
    *without("safari_upload", {"path": "<tmp>/a.txt"}),
    *each("safari_close_tab", {"tab": "7:2"}, {"window": [True, False], "tab": [""]}),
    *without("safari_close_tab", {"tab": "7:2"}),
    *each("safari_js", {"code": "1+2"}, {"tab": ["7:2", ""], "code": [""]}),
    *without("safari_js", {"code": "1+2"}),
    [call("show_app", app="Safari")],
    [call("safari_open", url="https://shop.example.org/"), call("show_app", app="safari")],
    [call("show_app", app="Mail")],
    [
        ("world", {"mail.settings_list": [{"name": "News", "forward_message": "kim@example.com"}]}),
        call("mail_settings", op="apply_rule", name="News", message_ids=[7]),
    ],
    [call("safari_read", tab="7:2", source=True, save_to="<tmp>/a.html")],
    [
        ("world", {"page.upload_attach": {"kind": "drop", "handled": True}}),
        call("safari_upload", path="<tmp>/a.txt"),
    ],
    [
        ("world", {"page.upload_attach": {"kind": "input", "files": []}}),
        call("safari_upload", path="<tmp>/a.txt"),
    ],
    [
        (
            "world",
            {
                "mail.settings_list": [
                    {"name": "News", "conditions": []},
                    {"name": "Bills", "conditions": []},
                ]
            },
        ),
        call("mail_settings", op="rules"),
    ],
]
# Run with the element of the page a form's submit button.
SUBMITS = [
    [call("safari_click")],
    [call("safari_click"), call("safari_click", confirm=CODE)],
    [call("safari_click", tab="7:2"), call("safari_click", tab="7:2", confirm=CODE)],
    [call("safari_submit")],
    [call("safari_submit"), call("safari_submit", confirm=CODE)],
    [call("safari_submit"), call("safari_submit", selector="form#other", confirm=CODE)],
]
# Run under `claude.permissions: safe`.
SAFE = [
    [call("safari_open", url="https://shop.example.org/")],
    [call("safari_open", url="https://shop.example.org/", to="reading_list")],
    [call("safari_open", to="mail")],
]


def build(safe: bool) -> Toolset:
    switches = dict.fromkeys(AutomationConfig.model_fields, False) | {"mail": True, "safari": True}
    typer = SimpleNamespace()

    async def put(text: str, app: str) -> str:
        return f"Pasted {len(text)} characters into {app}."

    typer.put = put
    mac = Mac(
        AutomationConfig(**switches),
        "the owner",
        parse=float,
        local=lambda ts: datetime.fromtimestamp(ts, UTC),
        queue_name="Queue",
        queue_file=Path("queue.json"),
        readable=lambda path: "the path is closed" if "closed" in path else None,
        writable=lambda path: None,
        chrome_env={},
        typer=typer,
        clipboard=None,
        safe=safe,
    )
    return Toolset(mac.tools(), None)


def fill(value, folder: str):
    if isinstance(value, str):
        return value.replace("<tmp>", folder)
    if isinstance(value, list):
        return [fill(item, folder) for item in value]
    if isinstance(value, dict):
        return {key: fill(item, folder) for key, item in value.items()}
    return value


def key(steps: list) -> str:
    return " > ".join(f"{tool} {json.dumps(args, sort_keys=True)}" for tool, args in steps)


async def outcome(world: World, steps: list, safe: bool, folder: str) -> dict:
    """Runs the calls of one case and returns what reached the Mac and what was said."""
    options = SimpleNamespace(mcp_servers={"jarvis": build(safe).server("jarvis")})
    world.calls, world.front, replies = [], TERMINAL, []
    for tool, args in steps:
        if tool == "world":
            world.answers.update(args)
            continue
        reply, failed = await invoke(options, tool, fill(args, folder))
        replies.append(("ERROR " if failed else "") + reply)
    said = json.dumps({"calls": world.calls, "replies": replies})
    said = said.replace(folder, "<tmp>")
    said = re.sub(r"data\\?\": \\?\"[A-Za-z0-9+/=]+", 'data": "<bytes>', said)
    return {**json.loads(said), "front": "back" if world.front == TERMINAL else "taken"}


@pytest.fixture
def world(monkeypatch, tmp_path):
    folder = Path(os.path.realpath(tmp_path))
    (folder / "a.txt").write_text("hello")
    (folder / "a.html").write_text("<p>")
    mac = World()

    async def run(self, *command: str, timeout_s: float | None = None) -> str:
        return await mac.run(*command)

    bookmarks = plistlib.dumps(
        {
            "Children": [
                {"URLString": "https://example.org/", "URIDictionary": {"title": "Docs"}},
                {"URLString": "https://example.com/", "URIDictionary": {"title": "Home"}},
            ]
        }
    )
    opened = Path.open

    def open_path(self, *args, **kwargs):
        if self.name == "Bookmarks.plist":
            return io.BytesIO(bookmarks)
        return opened(self, *args, **kwargs)

    monkeypatch.setattr(OsaRunner, "run", run)
    monkeypatch.setattr(Path, "open", open_path)
    monkeypatch.setattr(send_approval.secrets, "token_hex", lambda size: CODE)
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield mac, str(folder)
    monkeypatch.undo()
    time.tzset()


# Each case by its name, with the run's permission and the element of the page.
BY_NAME = {
    prefix + key(steps): (steps, safe, element)
    for cases, safe, element, prefix in (
        (CASES, False, ELEMENT, ""),
        (SUBMITS, False, BUTTON, "submit: "),
        (SAFE, True, ELEMENT, "safe: "),
    )
    for steps in cases
}


@pytest.mark.parametrize("case", BY_NAME)
async def test_each_argument_reaches_the_scripts_and_the_reply_as_recorded(world, case):
    mac, folder = world
    steps, safe, mac.element = BY_NAME[case]
    check(EXPECTED, BY_NAME, case, await outcome(mac, steps, safe, folder))


def test_the_table_holds_the_cases():
    check_rows(EXPECTED, BY_NAME)
