import json
import re
from typing import NamedTuple

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, LOCATE, MailApp
from jarvis.mac.mail_header import MailHeader
from jarvis.mac.mail_reader import _header

MAILBOXES = """function run(a){const mail=Application("com.apple.mail");const out=[];
function one(account,b){out.push({account:account,name:b.name(),unread:b.unreadCount()})}
function many(account,boxes){const names=boxes.name(),unread=boxes.unreadCount();
for(let i=0;i<names.length;i++){out.push({account:account,name:names[i],unread:unread[i]})}}
one("",mail.inbox);one("",mail.sentMailbox);one("",mail.junkMailbox);
one("",mail.trashMailbox);one("",mail.draftsMailbox);
many("On My Mac",mail.mailboxes);
const accounts=mail.accounts;
for(let i=0;i<accounts.length;i++){many(accounts[i].name(),accounts[i].mailboxes)}
return JSON.stringify(out)}"""

LIST = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const want=parseInt(a[2]);const skip=parseInt(a[3]);
const tests=[];if(a[4]==="true"){tests.push({readStatus:false});}
if(a[5]==="true"){tests.push({flaggedStatus:true});}
const b=box(mail,a[0],a[1]);
let msgs=b.messages;
if(tests.length){msgs=msgs.whose(tests.length===1?tests[0]:{_and:tests});}
const ids=msgs.id();const dates=msgs.dateReceived();
const order=ids.map(function(id,i){return [dates[i]?dates[i].getTime():0,id]});
order.sort(function(x,y){return y[0]-x[0]});
const items=order.slice(skip,skip+want).map(function(p){const id=p[1];const m=b.messages.byId(id);
return {id:id,date:m.dateReceived().toISOString(),from:m.sender(),subject:m.subject(),
read:m.readStatus(),flagged:m.flaggedStatus()}});
return JSON.stringify({total:ids.length,items:items})}"""
)

PLACE = """function place(mail,acc,name){if(name!=="sent"){return box(mail,acc,name);}
if(!acc){return mail.sentMailbox;}
const a=mail.accounts.byName(acc);if(!a.exists())throw new Error("NO_ACCOUNT");
try{if(a.sentMailbox.exists()){return a.sentMailbox;}}catch(e){}
const i=a.mailboxes.name().findIndex(function(n){return /^sent/i.test(n)});
if(i<0)throw new Error("NO_MAILBOX");return a.mailboxes[i];}
"""

SUBJECTS = (
    LOCATE
    + PLACE
    + r"""function stem(s){return String(s).replace(
/^\s*((re|fwd?|aw|wg|sv)\s*(\[\d+\])?\s*:\s*)+/i,"").trim().toLowerCase()}
function run(a){const mail=Application("com.apple.mail");
const msgs=place(mail,a[0],a[1]).messages;
const ids=msgs.id(),subjects=msgs.subject(),dates=msgs.dateReceived();
const out=[];for(let i=0;i<ids.length;i++){if(stem(subjects[i])===a[2]){
out.push({id:ids[i],date:dates[i].toISOString()})}}
out.sort(function(x,y){return x.date<y.date?1:(x.date>y.date?-1:0)});
return JSON.stringify(out.slice(0,50))}"""
)

HEADERS_MANY = (
    LOCATE
    + PLACE
    + """function run(a){const mail=Application("com.apple.mail");
const all=place(mail,a[0],a[1]).messages;
const ids=JSON.parse(a[2]);const items=[];let skipped=0;
for(let i=0;i<ids.length;i++){try{const m=all.byId(ids[i]);
items.push({id:m.id(),subject:m.subject(),from:m.sender(),
date:m.dateReceived().toISOString(),headers:m.allHeaders()})}catch(e){skipped++}}
return JSON.stringify({items:items,skipped:skipped})}"""
)

HEADERS = (
    LOCATE
    + PLACE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(place(mail,a[0],a[1]),a[2]);
const owner=(function(){try{return m.mailbox().account().name()}catch(e){return ""}})();
return JSON.stringify({id:m.id(),subject:m.subject(),from:m.sender(),
date:m.dateReceived().toISOString(),account:owner,headers:m.allHeaders()})}"""
)

PREFIX = re.compile(r"^\s*((re|fwd?|aw|wg|sv)\s*(\[\d+\])?\s*:\s*)+", re.IGNORECASE)
BOXES = ("inbox", "sent")
CANDIDATES = 50


class _Mail(NamedTuple):
    """One message with the header values that link it into a thread."""

    header: MailHeader
    message_id: str
    links: frozenset[str]


class MailLister:
    """Lists the owner's mailboxes, messages and threads through Mail's scripting.

    `mailboxes()` returns each mailbox with its account, name and unread count, read in bulk
    per container: the inbox, sent, junk, trash and drafts mailboxes, the On My Mac mailboxes and
    every account's mailboxes. `messages(n, ...)` returns the mailbox's total and one page of its
    headers. The page is the mailbox's id list from `offset`, read in bulk, and each message is
    read by its id; the list is taken as newest first. `thread(message_id, ...)` returns the
    message and the messages linked to it, oldest first, with the number of candidates whose
    headers failed to read. A message links through its Message-ID, its In-Reply-To and its
    References headers. The candidates are the newest 50 messages whose subject, without Re: and
    Fwd: prefixes, equals the message's subject, read from the inbox and the sent mailbox of the
    message's own account; a message on On My Mac reads All Inboxes and All Sent. Their headers
    are read by id, and a candidate whose read fails is skipped. Every listed message is recorded in
    `places` with its account and mailbox, so a later read locates it by id. Each call holds the
    front like the reads of `MailReader`.
    """

    def __init__(self, app: MailApp, keeper: FocusKeeper):
        self._app = app
        self._keeper = keeper
        self.places: dict[int, tuple[str, str]] = {}

    async def mailboxes(self) -> list[dict]:
        """Returns each mailbox with its account, name and unread count."""
        before = await self._keeper.front()
        try:
            await self._app.start()
            listed = await self._app.ask_loaded(MAILBOXES)
        finally:
            await self._keeper.restore(before, BUNDLE)
        return json.loads(listed)

    async def messages(
        self,
        n: int,
        offset: int = 0,
        account: str = "",
        mailbox: str = "inbox",
        unread_only: bool = False,
        flagged_only: bool = False,
    ) -> tuple[int, list[MailHeader]]:
        """Returns the mailbox's total and up to `n` headers from `offset`, newest first."""
        before = await self._keeper.front()
        try:
            await self._app.start()
            listed = await self._app.ask_loaded(
                LIST,
                account,
                mailbox,
                str(n),
                str(offset),
                _flag(unread_only),
                _flag(flagged_only),
            )
        finally:
            await self._keeper.restore(before, BUNDLE)
        page = json.loads(listed)
        headers = [_header(item, account, mailbox) for item in page["items"]]
        self._place(headers)
        return page["total"], headers

    async def thread(
        self, message_id: int, account: str = "", mailbox: str = "inbox"
    ) -> tuple[list[MailHeader], int]:
        """Returns the message's thread oldest first, and the number of candidates skipped."""
        before = await self._keeper.front()
        try:
            await self._app.start()
            root = _mail(
                json.loads(await self._app.ask_loaded(HEADERS, account, mailbox, str(message_id))),
                account,
                mailbox,
            )
            stem = _stem(root.header.subject)
            scope = [(root.header.account, name) for name in BOXES]
            found: list[tuple[str, str, str, int]] = []
            for owner, name in scope:
                listed = json.loads(await self._app.ask_loaded(SUBJECTS, owner, name, stem))
                found.extend((item["date"], owner, name, item["id"]) for item in listed)
            newest = sorted(found, reverse=True)[:CANDIDATES]
            others: list[_Mail] = []
            skipped = 0
            for owner, name in scope:
                ids = [cand for _, o, box, cand in newest if (o, box) == (owner, name)]
                if ids:
                    page = json.loads(
                        await self._app.ask_loaded(HEADERS_MANY, owner, name, json.dumps(ids))
                    )
                    others.extend(_mail(item, owner, name) for item in page["items"])
                    skipped += page["skipped"]
        finally:
            await self._keeper.restore(before, BUNDLE)
        thread = _thread(root, others)
        self._place(thread)
        return thread, skipped

    def _place(self, headers: list[MailHeader]):
        """Records the account and mailbox of each listed message by its id."""
        for header in headers:
            self.places[header.message_id] = (header.account, header.mailbox)


def _flag(value: bool) -> str:
    return "true" if value else "false"


def _stem(subject: str) -> str:
    return PREFIX.sub("", subject).strip().lower()


def _field(headers: str, name: str) -> str:
    match = re.search(rf"^{name}:(.*(?:\r?\n[ \t].*)*)", headers, re.MULTILINE | re.IGNORECASE)
    return match.group(1) if match else ""


def _tokens(headers: str, name: str) -> list[str]:
    return re.findall(r"<([^>]+)>", _field(headers, name))


def _mail(item: dict, account: str, mailbox: str) -> _Mail:
    headers = item["headers"]
    ids = _tokens(headers, "Message-ID")
    return _Mail(
        header=_header(item, account, mailbox),
        message_id=ids[0] if ids else "",
        links=frozenset(_tokens(headers, "In-Reply-To") + _tokens(headers, "References")),
    )


def _thread(root: _Mail, others: list[_Mail]) -> list[MailHeader]:
    members = [root]
    known = {root.message_id, *root.links} - {""}
    pending = {mail.message_id: mail for mail in others if mail.message_id}
    pending.pop(root.message_id, None)
    grew = True
    while grew:
        grew = False
        for key, mail in list(pending.items()):
            if key in known or mail.links & known:
                members.append(mail)
                known |= {key, *mail.links}
                del pending[key]
                grew = True
    ordered = sorted(members, key=lambda mail: mail.header.received_ts)
    return [mail.header for mail in ordered]
