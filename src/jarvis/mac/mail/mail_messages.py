import json
import os
from pathlib import Path

from jarvis.mac.mail.mail_app import LOCATE, TIMEOUT_S, TO_BOX, MailApp
from jarvis.mac.mail.mail_header import MailHeader
from jarvis.mac.mail.mail_search_result import MailSearchResult
from jarvis.mac.mail.mail_thread import ThreadMail, linked, stem, thread_mail
from jarvis.mac.mail.message_args import (
    FLAG_COLORS,
    SEARCH_DAYS,
    Listing,
    Mark,
    Search,
)
from jarvis.mac.mail.message_text import message_text
from jarvis.mac.osa_error import OsaError
from jarvis.mac.scripted_app import flag
from jarvis.tools import Args

UNREAD = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const b=box(mail,a[0],a[1]);const msgs=b.messages.whose({readStatus:false});
const want=parseInt(a[2]);const out=[];const n=Math.min(msgs.length,want);
for(let i=0;i<n;i++){const m=msgs[i];out.push({id:m.id(),from:m.sender(),
subject:m.subject(),date:m.dateReceived().toISOString(),
read:m.readStatus(),flagged:m.flaggedStatus()});}
return JSON.stringify(out)}"""
)

COUNT = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
return String(box(mail,a[0],a[1]).unreadCount())}"""
)

BODY = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(mail,a[0],a[1],a[2]);const f=m.mailAttachments;
const names=f.name(),sizes=f.fileSize(),loaded=f.downloaded();
const files=names.map(function(n,i){return {name:n,size:sizes[i],downloaded:loaded[i]}});
const out={content:m.content(),attachments:files,to:m.toRecipients.address(),
cc:m.ccRecipients.address(),bcc:m.bccRecipients.address(),reply_to:m.replyTo()||"",
sent:m.dateSent().toISOString(),size:m.messageSize(),message_id:m.messageId(),
replied:m.wasRepliedTo(),forwarded:m.wasForwarded(),redirected:m.wasRedirected()};
if(a[3]==="true"){out.headers=m.allHeaders();}
if(a[4]==="true"){out.source=m.source();}
if(a[5]==="true"){mail.open(m);mail.activate();}
return JSON.stringify(out)}"""
)

HEADER = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(mail,a[0],a[1],a[2]);
const by=(function(){try{return m.mailbox().account().name()}catch(e){return a[0]}})();
return JSON.stringify({id:m.id(),from:m.sender(),subject:m.subject(),
date:m.dateReceived().toISOString(),received_by:by})}"""
)

INBOXES = """function run(a){const mail=Application("com.apple.mail");const out=[];
const accounts=mail.accounts();
for(let i=0;i<accounts.length;i++){const list=accounts[i].mailboxes();
for(let j=0;j<list.length;j++){const name=list[j].name();
if(name.toLowerCase()==="inbox"){out.push([accounts[i].name(),name]);}}}
return JSON.stringify(out)}"""

SEARCH = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const q=a[2];const want=parseInt(a[3]);const searched=box(mail,a[0],a[1]);
const since=new Date(Date.now()-parseFloat(a[5])*86400000);
const parts=[{_or:[{subject:{_contains:q}},{sender:{_contains:q}}]},
{dateReceived:{_greaterThan:since}}];
if(a[4]==="true"){parts.push({readStatus:false});}
const filter={_and:parts};
const out=[];
const r=searched.messages.whose(filter);
const n=Math.min(r.length,want);
const account=(function(){try{return searched.account().name()}catch(e){return a[0]}})();
const name=searched.name();
for(let i=0;i<n;i++){const m=r[i];out.push({id:m.id(),from:m.sender(),subject:m.subject(),
date:m.dateReceived().toISOString(),account:account,mailbox:name});}
out.sort(function(x,y){return y.date<x.date?-1:(y.date>x.date?1:0)});
return JSON.stringify(out.slice(0,want))}"""
)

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

SUBJECTS = (
    LOCATE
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
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(mail,a[0],a[1],a[2]);
const owner=(function(){try{return m.mailbox().account().name()}catch(e){return ""}})();
return JSON.stringify({id:m.id(),subject:m.subject(),from:m.sender(),
date:m.dateReceived().toISOString(),account:owner,headers:m.allHeaders()})}"""
)

MARK = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(mail,a[0],a[1],a[2]);
if(a[3]){m.readStatus=(a[3]==="true");}
if(a[4]){m.flaggedStatus=(a[4]==="true");}
if(a[5]){m.flagIndex=parseInt(a[5]);}
if(a[6]){m.junkMailStatus=(a[6]==="true");}
if(a[7]){m.backgroundColor=a[7];}
return "ok"}"""
)

TRASH_NAMES = {"trash", "deleted messages", "deleted items", "bin"}

IS_TRASH = (
    TO_BOX
    + """function run(a){const mail=Application("com.apple.mail");
const names=JSON.parse(a[2]);const dest=toBox(mail,a[0],a[1]);const trash=mail.trashMailbox;
const home=function(box){try{return box.account().name()}catch(e){return ""}};
const up=function(box){try{const c=box.container();c.name();return c}catch(e){return null}};
let kids=[];try{kids=trash.mailboxes()}catch(e){return "unknown"}
if(!kids.length){return "unknown";}
for(let box=dest,d=0;box!==null&&d<10;box=up(box),d++){
const name=box.name();const acc=home(box);
if(names.indexOf(name.toLowerCase())>=0){return "true";}
if(name===trash.name()&&acc===home(trash)){return "true";}
for(let i=0;i<kids.length;i++){if(kids[i].name()===name&&home(kids[i])===acc){return "true";}}}
return "false"}"""
)

MOVE = (
    LOCATE
    + TO_BOX
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(mail,a[0],a[1],a[2]);mail.move(m,{to:toBox(mail,a[3],a[4])});return "ok"}"""
)

COPY = (
    LOCATE
    + TO_BOX
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(mail,a[0],a[1],a[2]);
mail.duplicate(m,{to:toBox(mail,a[3],a[4])});return "ok"}"""
)

REDIRECT = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(mail,a[0],a[1],a[2]);
const r=mail.redirect(m,{openingWindow:false});const to=JSON.parse(a[3]);
for(let i=0;i<to.length;i++){r.toRecipients.push(mail.ToRecipient({address:to[i]}));}
r.send();return "ok"}"""
)

TRASH = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
mail.delete(message(mail,a[0],a[1],a[2]));return "ok"}"""
)

ATTACHMENT_NAMES = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
return JSON.stringify(message(mail,a[0],a[1],a[2]).mailAttachments.name())}"""
)

SAVE_ATTACHMENTS = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const files=message(mail,a[0],a[1],a[2]).mailAttachments();const paths=JSON.parse(a[3]);
for(let i=0;i<paths.length;i++){mail.save(files[i],{in:Path(paths[i])});}return "ok"}"""
)

GUARD = 40000
"""The most characters of one message body, its headers or its source a tool returns."""

SEARCH_BOX_S = 15.0
"""The longest one inbox takes for one search script, in seconds."""

BOXES = ("inbox", "sent")
CANDIDATES = 50


class MailMessages:
    """The owner's messages: listed, searched, read, marked, filed, redirected and trashed.

    A message is named by its id with its `account` and `mailbox`; the empty account with
    `inbox` is the unified inbox, and `sent` is an account's sent mailbox, whatever its name.
    Every listing records where it showed each message, and `find` answers that place. Every
    call gives the front back to the app that held it, except a `read` that shows the message.
    """

    def __init__(self, app: MailApp, guard: int = GUARD, search_box_s: float = SEARCH_BOX_S):
        """Reads and files through `app`.

        Args:
            app: Mail.
            guard: The most characters of a body, its headers or its source a read returns.
            search_box_s: The longest one inbox takes for a search, in seconds.
        """
        self.search_box_s = search_box_s
        self._places: dict[int, tuple[str, str]] = {}
        self._app = app
        self._guard = guard

    def find(self, message_id: int, named: Args) -> tuple[str, str]:
        """Returns the account and mailbox to reach a message in.

        Args:
            message_id: The message's id.
            named: The arguments of the call: an `account` or `mailbox` they give is the place,
                else the last listing that showed the message says it, else the unified inbox.
        """
        if named.model_fields_set & {"account", "mailbox"}:
            return named.account, named.mailbox
        return self._places.get(message_id, ("", "inbox"))

    async def unread(self, n: int, account: str, mailbox: str) -> tuple[int, list[MailHeader]]:
        """Returns the unread count and the headers of up to `n` messages, newest first."""
        async with self._app.visit():
            count = int(await self._app.run_loaded(COUNT, account, mailbox))
            listed = await self._app.run_loaded(UNREAD, account, mailbox, str(n))
        headers = _headers(listed, account, mailbox)
        self._place(headers, (account, mailbox))
        return count, headers

    async def read(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        headers: bool = False,
        source: bool = False,
        show: bool = False,
    ) -> str:
        """Returns the message's body with its attachments, recipients and header lines.

        Args:
            message_id: The message's id.
            account: Its account.
            mailbox: Its mailbox.
            headers: Adds every header line.
            source: Adds the raw message.
            show: Opens the message in a Mail window that stays in front.
        """
        args = (account, mailbox, str(message_id), flag(headers), flag(source), flag(show))
        if show:
            await self._app.start()
            listed = await self._app.run_loaded(BODY, *args)
        else:
            listed = await self._app.ask_loaded(BODY, *args)
        return message_text(json.loads(listed), self._guard)

    async def header(self, message_id: int, account: str, mailbox: str) -> MailHeader:
        """Returns one message's sender, subject and receipt time, with its mailbox address."""
        listed = await self._app.ask_loaded(HEADER, account, mailbox, str(message_id))
        return MailHeader.parse(json.loads(listed), account, mailbox)

    async def search(self, wanted: Search) -> MailSearchResult:
        """Returns the newest messages whose subject or sender holds the query.

        A named mailbox answers in one script call and raises `TimeoutError` past
        `search_box_s`. Without one, each account's inbox is searched in turn, each within that
        limit and each releasing Mail to other callers, until the wanted count is in; an inbox
        that runs past it is named in `skipped`. Each mailbox hands over at most its first
        matches.
        """
        args = (
            wanted.query,
            str(wanted.n),
            flag(wanted.unread_only),
            str(SEARCH_DAYS if wanted.days is None else wanted.days),
        )
        account, mailbox = wanted.account, wanted.mailbox
        async with self._app.visit():
            if account or mailbox.lower() != "inbox":
                listed = await self._app.run(
                    SEARCH, account, mailbox, *args, timeout_s=self.search_box_s
                )
                found = _headers(listed, account, mailbox)
                self._place(found, (account, mailbox))
                return MailSearchResult(headers=found)
            headers: list[MailHeader] = []
            skipped: list[str] = []
            for name, inbox in json.loads(await self._app.run(INBOXES)):
                if len(headers) >= wanted.n:
                    break
                try:
                    listed = await self._app.run(
                        SEARCH, name, inbox, *args, timeout_s=self.search_box_s
                    )
                except TimeoutError:
                    skipped.append(name)
                    continue
                headers.extend(_headers(listed, name, inbox))
        headers.sort(key=lambda header: header.received_ts, reverse=True)
        self._place(headers[: wanted.n])
        return MailSearchResult(headers=headers[: wanted.n], skipped=skipped)

    async def messages(self, page: Listing) -> tuple[int, list[MailHeader]]:
        """Returns the mailbox's total and the headers of one page, newest first."""
        listed = json.loads(
            await self._app.ask_loaded(
                LIST,
                page.account,
                page.mailbox,
                str(page.n),
                str(page.offset),
                flag(page.unread_only),
                flag(page.flagged_only),
            )
        )
        headers = [MailHeader.parse(item, page.account, page.mailbox) for item in listed["items"]]
        self._place(headers)
        return listed["total"], headers

    async def thread(
        self, message_id: int, account: str, mailbox: str
    ) -> tuple[list[MailHeader], int]:
        """Returns the message's thread oldest first, and the number of candidates skipped.

        The candidates are the newest `CANDIDATES` messages of the same subject in the inbox
        and the sent mailbox of the message's account.
        """
        async with self._app.visit():
            root = thread_mail(
                json.loads(await self._app.run_loaded(HEADERS, account, mailbox, str(message_id))),
                account,
                mailbox,
            )
            subject = stem(root.header.subject)
            scope = [(root.header.account, name) for name in BOXES]
            found: list[tuple[str, str, str, int]] = []
            for owner, name in scope:
                listed = json.loads(await self._app.run_loaded(SUBJECTS, owner, name, subject))
                found.extend((item["date"], owner, name, item["id"]) for item in listed)
            newest = sorted(found, reverse=True)[:CANDIDATES]
            others: list[ThreadMail] = []
            skipped = 0
            for owner, name in scope:
                ids = [cand for _, o, box, cand in newest if (o, box) == (owner, name)]
                if ids:
                    page = json.loads(
                        await self._app.run_loaded(HEADERS_MANY, owner, name, json.dumps(ids))
                    )
                    others.extend(thread_mail(item, owner, name) for item in page["items"])
                    skipped += page["skipped"]
        thread = linked(root, others)
        self._place(thread)
        if not root.header.account:
            self._place([root.header], (account, mailbox))
        return thread, skipped

    async def mark(self, states: Mark, account: str, mailbox: str) -> str:
        """Sets the states given on the message and returns a line naming the changes."""
        read, flagged, junk = states.mark_read, states.flagged, states.junk
        await self._app.ask(
            MARK,
            account,
            mailbox,
            str(states.message_id),
            flag(read),
            flag(flagged),
            "" if states.flag_color is None else str(FLAG_COLORS[states.flag_color]),
            flag(junk),
            states.color or "",
        )
        changes = []
        if read is not None:
            changes.append("read" if read else "unread")
        if flagged is not None:
            changes.append("flagged" if flagged else "unflagged")
        if states.flag_color is not None:
            changes.append(f"the {states.flag_color} flag")
        if junk is not None:
            changes.append("junk" if junk else "cleared of junk")
        if states.color is not None:
            changes.append(f"background {states.color}")
        return f"Message {states.message_id}: {', '.join(changes)}."

    async def move(
        self, message_id: int, account: str, mailbox: str, to_account: str, to_mailbox: str
    ) -> str:
        """Files one message in another mailbox and returns a line naming where it went."""
        await self._app.ask(MOVE, account, mailbox, str(message_id), to_account, to_mailbox)
        where = f"{to_account}/{to_mailbox}" if to_account else to_mailbox
        return f"Moved message {message_id} to {where}."

    async def is_trash(self, to_account: str, to_mailbox: str) -> bool:
        """Returns whether a move to the destination counts as a delete.

        A destination counts as a move only when Mail resolves it and finds it and every
        mailbox that holds it outside its trash mailbox, the trash's per-account children and
        `TRASH_NAMES`. A path segment named in `TRASH_NAMES`, in any account, counts as a
        delete at once. An error or a timeout of Mail counts as a delete. A destination that
        Mail lacks raises `ValueError`.
        """
        if any(part.strip().lower() in TRASH_NAMES for part in to_mailbox.split("/")):
            return True
        try:
            answer = await self._app.ask(
                IS_TRASH, to_account, to_mailbox, json.dumps(sorted(TRASH_NAMES))
            )
        except (OsaError, TimeoutError):
            return True
        return answer != "false"

    async def copy(
        self, message_id: int, account: str, mailbox: str, to_account: str, to_mailbox: str
    ) -> str:
        """Copies one message into another mailbox and returns a line naming where it went."""
        await self._app.ask(COPY, account, mailbox, str(message_id), to_account, to_mailbox)
        where = f"{to_account}/{to_mailbox}" if to_account else to_mailbox
        return f"Copied message {message_id} to {where}."

    async def redirect(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Redirects one message, its original sender kept, and returns a line naming them."""
        await self._app.ask(
            REDIRECT, account, mailbox, str(message_id), json.dumps(to), timeout_s=TIMEOUT_S
        )
        return f"Redirected message {message_id} to {', '.join(to)}."

    async def trash(self, message_id: int, account: str, mailbox: str) -> str:
        """Moves one message to the Trash and returns a line naming it."""
        await self._app.ask(TRASH, account, mailbox, str(message_id), timeout_s=TIMEOUT_S)
        return f"Moved message {message_id} to the Trash."

    async def save_attachments(
        self, message_id: int, account: str, mailbox: str, folder: str
    ) -> list[str]:
        """Saves every attachment of one message into `folder` and returns the saved paths.

        Each file keeps its name; a name already taken in the folder gets a number before its
        ending, and the file there stays as it is.
        """
        listed = await self._app.ask(ATTACHMENT_NAMES, account, mailbox, str(message_id))
        paths: list[str] = []
        for name in json.loads(listed):
            paths.append(_free(folder, name, paths))
        if paths:
            await self._app.ask(
                SAVE_ATTACHMENTS, account, mailbox, str(message_id), json.dumps(paths)
            )
        return paths

    def _place(self, headers: list[MailHeader], asked: tuple[str, str] | None = None):
        for header in headers:
            self._places[header.message_id] = asked or (header.account, header.mailbox)


def _headers(listed: str, account: str, mailbox: str) -> list[MailHeader]:
    headers = [MailHeader.parse(item, account, mailbox) for item in json.loads(listed)]
    headers.sort(key=lambda header: header.received_ts, reverse=True)
    return headers


def _free(folder: str, name: str, taken: list[str]) -> str:
    base = Path(name).name
    if base in ("", ".", ".."):
        base = "attachment"
    stem_, suffix = Path(base).stem, Path(base).suffix
    path = os.path.join(folder, base)
    number = 2
    while os.path.exists(path) or path in taken:
        path = os.path.join(folder, f"{stem_} {number}{suffix}")
        number += 1
    return path
