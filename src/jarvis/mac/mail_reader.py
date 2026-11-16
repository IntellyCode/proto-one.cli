import asyncio
import json
import time
from collections.abc import Callable
from datetime import datetime

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, LOCATE, MailApp
from jarvis.mac.mail_header import MailHeader
from jarvis.mac.mail_search_result import MailSearchResult

UNREAD = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const b=box(mail,a[0],a[1]);const msgs=b.messages.whose({readStatus:false});
const want=parseInt(a[2]);const out=[];const n=Math.min(msgs.length,want);
for(let i=0;i<n;i++){const m=msgs[i];out.push({id:m.id(),from:m.sender(),
subject:m.subject(),date:m.dateReceived().toISOString(),
read:m.readStatus(),flagged:m.flaggedStatus()});}
return JSON.stringify(out)}"""

COUNT = LOCATE + """function run(a){const mail=Application("com.apple.mail");
return String(box(mail,a[0],a[1]).unreadCount())}"""

BODY = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
return JSON.stringify({content:m.content(),attachments:m.mailAttachments.name(),
to:m.toRecipients.address(),cc:m.ccRecipients.address()})}"""

HEADER = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const by=(function(){try{return m.mailbox().account().name()}catch(e){return a[0]}})();
return JSON.stringify({id:m.id(),from:m.sender(),subject:m.subject(),
date:m.dateReceived().toISOString(),received_by:by,
to:m.toRecipients.address(),cc:m.ccRecipients.address()})}"""

REPLY = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.reply(m,{openingWindow:true});r.content=a[3]+"\\n\\n"+r.content();
mail.activate();return r.subject()}"""

WINDOWS = 'function run(a){return JSON.stringify(Application("com.apple.mail").windows.name())}'

INBOXES = """function run(a){const mail=Application("com.apple.mail");const out=[];
const accounts=mail.accounts();
for(let i=0;i<accounts.length;i++){const list=accounts[i].mailboxes();
for(let j=0;j<list.length;j++){const name=list[j].name();
if(name.toLowerCase()==="inbox"){out.push([accounts[i].name(),name]);}}}
return JSON.stringify(out)}"""

SEARCH = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const q=a[2];const want=parseInt(a[3]);const boxes=[box(mail,a[0],a[1])];
const since=new Date(Date.now()-parseFloat(a[5])*86400000);
const parts=[{_or:[{subject:{_contains:q}},{sender:{_contains:q}}]},
{dateReceived:{_greaterThan:since}}];
if(a[4]==="true"){parts.push({readStatus:false});}
const filter={_and:parts};
const out=[];
for(let b=0;b<boxes.length;b++){
const r=boxes[b].messages.whose(filter);
const n=Math.min(r.length,want);
const account=(function(){try{return boxes[b].account().name()}catch(e){return a[0]}})();
const name=boxes[b].name();
for(let i=0;i<n;i++){const m=r[i];out.push({id:m.id(),from:m.sender(),subject:m.subject(),
date:m.dateReceived().toISOString(),account:account,mailbox:name});}}
out.sort(function(x,y){return y.date<x.date?-1:(y.date>x.date?1:0)});
return JSON.stringify(out.slice(0,want))}"""

ADDRESSES = (
    'function run(a){return JSON.stringify(Application("com.apple.mail")'
    ".accounts.emailAddresses())}"
)

ACCOUNTS = """function run(a){const mail=Application("com.apple.mail");const out=[];
const n=mail.accounts.length;
for(let i=0;i<n;i++){const acc=mail.accounts[i];const boxes=[];
const c=acc.mailboxes.length;
for(let j=0;j<c;j++){boxes.push({name:acc.mailboxes[j].name(),
unreadCount:acc.mailboxes[j].unreadCount()});}
out.push({name:acc.name(),emailAddresses:acc.emailAddresses(),mailboxes:boxes});}
return JSON.stringify(out)}"""


class MailReader:
    """Reads the owner's mail through Mail's scripting and opens reply windows.

    Every call runs a fixed script from this module through `MailApp`. Reads ask Mail only
    while it runs; a closed Mail is launched hidden first. `unread(n)` returns the count of
    unread messages and the headers of up to `n` of them, newest first. `read(message_id)`
    returns one message's body with its attachments and recipients, the body cut at `guard`
    characters. `search(query, n)` returns a `MailSearchResult` of the messages whose subject or
    sender holds `query` and that arrived within the last `days` days (`search_days` when
    unset). One named mailbox answers in one script call of at most `search_box_s` seconds and
    raises `TimeoutError` past it. Without a mailbox, one script call per account inbox runs in
    order, each within `search_box_s` seconds and each releasing Mail to other callers before
    the next; the search stops once `n` messages are in, names each inbox that timed out in
    `skipped`, and returns the newest `n`. Each mailbox hands over at most its first `n`
    matches. `accounts()` returns every account with its addresses and mailboxes. The default
    address is the unified inbox; `account` and `mailbox` name another. A read or a reply that
    meets Mail loading its inbox runs again every `poll_s` seconds until Mail answers or `timeout_s`
    seconds pass. A read takes the front before it starts and gives the front back to the app
    that held it before it returns. `reply(message_id, text)` opens the reply window to that
    message with `text` above the quoted original, brings Mail in front, and returns the
    window's subject once Mail lists a window of that name, within `window_s` seconds; the
    owner sends the reply. `addresses()` returns the addresses of every account, read once per
    run.
    """

    def __init__(
        self,
        app: MailApp,
        keeper: FocusKeeper,
        guard: int,
        poll_s: float,
        window_s: float,
        search_days: int,
        search_box_s: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.search_days = search_days
        self.search_box_s = search_box_s
        self._app = app
        self._keeper = keeper
        self._guard = guard
        self._poll_s = poll_s
        self._window_s = window_s
        self._addresses: set[str] = set()
        self._clock = clock

    async def unread(
        self, n: int, account: str = "", mailbox: str = "inbox"
    ) -> tuple[int, list[MailHeader]]:
        """Returns the unread count and the headers of up to `n` messages, newest first."""
        before = await self._keeper.front()
        try:
            await self._app.start()
            count = int(await self._app.ask_loaded(COUNT, account, mailbox))
            listed = await self._app.ask_loaded(UNREAD, account, mailbox, str(n))
        finally:
            await self._keeper.restore(before, BUNDLE)
        return count, _headers(listed, account, mailbox)

    async def read(self, message_id: int, account: str = "", mailbox: str = "inbox") -> str:
        """Returns the message's body with its attachments and recipients, cut at `guard`."""
        before = await self._keeper.front()
        try:
            await self._app.start()
            listed = await self._app.ask_loaded(BODY, account, mailbox, str(message_id))
        finally:
            await self._keeper.restore(before, BUNDLE)
        return _message_text(json.loads(listed), self._guard)

    async def header(
        self, message_id: str, account: str = "", mailbox: str = "inbox"
    ) -> MailHeader:
        """Returns one message's sender, subject and receipt time, with its mailbox address."""
        before = await self._keeper.front()
        try:
            await self._app.start()
            listed = await self._app.ask_loaded(HEADER, account, mailbox, message_id)
        finally:
            await self._keeper.restore(before, BUNDLE)
        return _header(json.loads(listed), account, mailbox)

    async def search(
        self,
        query: str,
        n: int,
        account: str = "",
        mailbox: str = "inbox",
        unread_only: bool = False,
        days: int | None = None,
    ) -> MailSearchResult:
        """Returns the newest `n` messages whose subject or sender holds `query`.

        Only messages of the last `days` days match, `search_days` when `days` is unset.
        """
        window = str(self.search_days if days is None else days)
        flag = "true" if unread_only else "false"
        before = await self._keeper.front()
        try:
            await self._app.start()
            if account or mailbox.lower() != "inbox":
                listed = await self._app.ask(
                    SEARCH, account, mailbox, query, str(n), flag, window,
                    timeout_s=self.search_box_s,
                )
                return MailSearchResult(headers=_headers(listed, account, mailbox))
            headers: list[MailHeader] = []
            skipped: list[str] = []
            for name, inbox in json.loads(await self._app.ask(INBOXES)):
                if len(headers) >= n:
                    break
                try:
                    listed = await self._app.ask(
                        SEARCH, name, inbox, query, str(n), flag, window,
                        timeout_s=self.search_box_s,
                    )
                except TimeoutError:
                    skipped.append(name)
                    continue
                headers.extend(_headers(listed, name, inbox))
        finally:
            await self._keeper.restore(before, BUNDLE)
        headers.sort(key=lambda header: header.received_ts, reverse=True)
        return MailSearchResult(headers=headers[:n], skipped=skipped)

    async def accounts(self) -> list[dict]:
        """Returns every account with its addresses and each mailbox's name and unread count."""
        before = await self._keeper.front()
        try:
            await self._app.start()
            listed = await self._app.ask_loaded(ACCOUNTS)
        finally:
            await self._keeper.restore(before, BUNDLE)
        return json.loads(listed)

    async def addresses(self) -> set[str]:
        """Returns the addresses of every Mail account, lower-cased, read once per run."""
        if not self._addresses:
            before = await self._keeper.front()
            try:
                await self._app.start()
                listed = await self._app.ask(ADDRESSES)
            finally:
                await self._keeper.restore(before, BUNDLE)
            self._addresses = {
                address.strip().lower()
                for account in json.loads(listed)
                for address in account
            }
        return set(self._addresses)

    async def reply(self, message_id: int, text: str) -> str | None:
        """Returns the reply window's subject once Mail lists it, or None at the deadline."""
        await self._app.start()
        subject = await self._app.ask_loaded(REPLY, "", "inbox", str(message_id), text)
        end = self._clock() + self._window_s
        while True:
            listed = json.loads(await self._app.ask(WINDOWS))
            if subject in listed:
                return subject
            if self._clock() >= end:
                return None
            await asyncio.sleep(self._poll_s)


def _header(item: dict, account: str, mailbox: str) -> MailHeader:
    return MailHeader(
        message_id=int(item["id"]),
        sender=item["from"],
        subject=item["subject"],
        received_ts=datetime.fromisoformat(item["date"].replace("Z", "+00:00")).timestamp(),
        account=item.get("account", account),
        mailbox=item.get("mailbox", mailbox),
        read=bool(item.get("read", False)),
        flagged=bool(item.get("flagged", False)),
        received_by=item.get("received_by", ""),
        to=list(item.get("to", [])),
        cc=list(item.get("cc", [])),
    )


def _headers(listed: str, account: str, mailbox: str) -> list[MailHeader]:
    headers = [_header(item, account, mailbox) for item in json.loads(listed)]
    headers.sort(key=lambda header: header.received_ts, reverse=True)
    return headers


def _message_text(item: dict, guard: int) -> str:
    body = item["content"]
    if len(body) > guard:
        rest = len(body) - guard
        body = f"{body[:guard]}\n[The message continues for {rest} more characters.]"
    lines = [body]
    if item["attachments"]:
        lines.append(f"[Attachments: {', '.join(item['attachments'])}]")
    recipients = []
    if item["to"]:
        recipients.append(f"To: {', '.join(item['to'])}")
    if item["cc"]:
        recipients.append(f"Cc: {', '.join(item['cc'])}")
    if recipients:
        lines.append(f"[{'; '.join(recipients)}]")
    return "\n".join(lines)
