import json
from typing import Any

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, LOCATE, OUTGOING, MailApp
from jarvis.mac.osa_error import OsaError

MARK = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
if(a[3]){m.readStatus=(a[3]==="true");}
if(a[4]){m.flaggedStatus=(a[4]==="true");}
if(a[5]){m.flagIndex=parseInt(a[5]);}
if(a[6]){m.junkMailStatus=(a[6]==="true");}
return "ok"}"""

TO_BOX = """function toBox(mail,acc,name){const special={inbox:"inbox",sent:"sentMailbox",
drafts:"draftsMailbox",trash:"trashMailbox",junk:"junkMailbox"};
if(!acc){const k=special[name.toLowerCase()];if(!k)throw new Error("NO_TO_MAILBOX");
return mail[k];}
const a=mail.accounts.byName(acc);if(!a.exists())throw new Error("NO_TO_ACCOUNT");
const b=a.mailboxes.byName(name);if(!b.exists())throw new Error("NO_TO_MAILBOX");return b;}
"""

TRASH_NAMES = {"trash", "deleted messages", "deleted items", "bin"}

IS_TRASH = TO_BOX + """function run(a){const mail=Application("com.apple.mail");
const names=JSON.parse(a[5]);const dest=toBox(mail,a[0],a[1]);const trash=mail.trashMailbox;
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

MOVE = LOCATE + TO_BOX + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);mail.move(m,{to:toBox(mail,a[3],a[4])});return "ok"}"""

COPY = LOCATE + TO_BOX + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
mail.duplicate(m,{to:toBox(mail,a[3],a[4])});return "ok"}"""

COMPOSE = OUTGOING + """function run(a){const mail=Application("com.apple.mail");
const msg=outgoing(mail,a,true);mail.activate();return String(msg.id())}"""

DRAFTS = """function run(a){const mail=Application("com.apple.mail");
return JSON.stringify(mail.outgoingMessages().map(function(m){return {id:m.id(),
subject:m.subject(),to:m.toRecipients().map(function(r){return r.address()})}}))}"""

DISCARD = """function run(a){const mail=Application("com.apple.mail");
const m=mail.outgoingMessages.byId(parseInt(a[0]));if(!m.exists())throw new Error("NO_DRAFT");
m.close({saving:"no"});return "ok"}"""

CHECK = 'function run(a){Application("com.apple.mail").checkForNewMail();return "ok"}'

ADD_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
acc.mailboxes.push(mail.Mailbox({name:a[1]}));return "ok"}"""

FLAG_COLORS = {
    "red": 0,
    "orange": 1,
    "yellow": 2,
    "green": 3,
    "blue": 4,
    "purple": 5,
    "gray": 6,
}


class MailEditor:
    """Marks, files, copies and moves Mail messages, and manages mailboxes.

    Every call starts a closed Mail hidden, and every other call gives the front back to the app
    that held it. `mark(message_id, account, mailbox, read, flagged, flag_color, junk)` sets each
    state given and returns a line naming the changes; `flag_color` is one of `FLAG_COLORS`.
    `move(message_id, account, mailbox, to_account, to_mailbox)` files one message in another
    mailbox; `copy` copies one message into another mailbox. `is_trash(to_account, to_mailbox)`
    tells whether a destination is a trash mailbox. `check()` asks Mail for new mail.
    `add_mailbox(account, name)` creates a mailbox in an account. `compose(to, cc, bcc, subject,
    body, sender, attachments, signature)` opens a new message in a Mail window, filled in, for
    the owner to send himself, and names its draft id; Mail comes to the front. `drafts()` lists
    the open drafts and `discard(draft_id)` closes one without saving it.
    """

    def __init__(self, app: MailApp, keeper: FocusKeeper):
        self._app = app
        self._keeper = keeper

    async def mark(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        read: bool | None = None,
        flagged: bool | None = None,
        flag_color: str | None = None,
        junk: bool | None = None,
    ) -> str:
        """Sets the read, flagged, flag colour and junk state given and returns a line."""
        await self._ask(
            MARK,
            account,
            mailbox,
            str(message_id),
            _flag(read),
            _flag(flagged),
            "" if flag_color is None else str(FLAG_COLORS[flag_color]),
            _flag(junk),
        )
        changes = []
        if read is not None:
            changes.append("read" if read else "unread")
        if flagged is not None:
            changes.append("flagged" if flagged else "unflagged")
        if flag_color is not None:
            changes.append(f"the {flag_color} flag")
        if junk is not None:
            changes.append("junk" if junk else "cleared of junk")
        return f"Message {message_id}: {', '.join(changes)}."

    async def move(
        self, message_id: int, account: str, mailbox: str, to_account: str, to_mailbox: str
    ) -> str:
        """Files one message in another mailbox and returns a line naming where it went."""
        await self._ask(MOVE, account, mailbox, str(message_id), to_account, to_mailbox)
        where = f"{to_account}/{to_mailbox}" if to_account else to_mailbox
        return f"Moved message {message_id} to {where}."

    async def is_trash(self, to_account: str, to_mailbox: str) -> bool:
        """Returns whether a move to the destination counts as a delete.

        A destination counts as a move only when Mail resolves it and finds it and every
        mailbox that holds it outside its trash mailbox, the trash's per-account children and
        `TRASH_NAMES`. A path segment named in `TRASH_NAMES`, in any account, counts as a
        delete at once. Every other answer of Mail, an error or a timeout included, counts as
        a delete. A destination that Mail lacks raises `ValueError`. The destination account
        and mailbox also fill argv slots 3 and 4, where Mail's missing-destination messages
        read them, and slot 5 holds `TRASH_NAMES` as JSON.
        """
        if any(part.strip().lower() in TRASH_NAMES for part in to_mailbox.split("/")):
            return True
        try:
            answer = await self._ask(
                IS_TRASH,
                to_account,
                to_mailbox,
                "",
                to_account,
                to_mailbox,
                json.dumps(sorted(TRASH_NAMES)),
            )
        except (OsaError, TimeoutError):
            return True
        return answer != "false"

    async def copy(
        self, message_id: int, account: str, mailbox: str, to_account: str, to_mailbox: str
    ) -> str:
        """Copies one message into another mailbox and returns a line naming where it went."""
        await self._ask(COPY, account, mailbox, str(message_id), to_account, to_mailbox)
        where = f"{to_account}/{to_mailbox}" if to_account else to_mailbox
        return f"Copied message {message_id} to {where}."

    async def check(self) -> str:
        """Asks Mail for new mail and returns a line saying it is checking."""
        await self._ask(CHECK)
        return "Mail is checking for new mail."

    async def add_mailbox(self, account: str, name: str) -> str:
        """Creates a mailbox in an account and returns a line naming it."""
        await self._ask(ADD_MAILBOX, account, name)
        return f"Added the mailbox {name} to {account}."

    async def compose(
        self,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        body: str,
        sender: str = "",
        attachments: list[str] | None = None,
        signature: str = "",
    ) -> str:
        """Opens a filled-in draft in a Mail window and returns a line naming it and its id."""
        await self._app.start()
        draft_id = await self._app.ask(
            COMPOSE,
            json.dumps(to),
            json.dumps(cc),
            json.dumps(bcc),
            subject,
            body,
            sender,
            json.dumps(attachments or []),
            signature,
        )
        return (
            f"The draft draft:{draft_id} «{subject}» to {', '.join(to)} is open in Mail "
            "for the owner to read and send."
        )

    async def drafts(self) -> list[dict[str, Any]]:
        """Returns the open drafts, each with its `id`, `subject` and `to` addresses."""
        await self._app.start()
        return json.loads(await self._app.ask(DRAFTS))

    async def discard(self, draft_id: int) -> str:
        """Closes the open draft without saving it and returns a line naming it."""
        await self._app.start()
        await self._app.ask(DISCARD, str(draft_id))
        return f"Discarded the draft draft:{draft_id}."

    async def _ask(self, script: str, *args: str) -> str:
        before = await self._keeper.front()
        try:
            await self._app.start()
            return await self._app.ask(script, *args)
        finally:
            await self._keeper.restore(before, BUNDLE)


def _flag(value: bool | None) -> str:
    if value is None:
        return ""
    return "true" if value else "false"
