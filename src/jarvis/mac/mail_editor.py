import json
import os
from pathlib import Path
from typing import Any

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, FIND_DRAFT, LOCATE, OUTGOING, MailApp
from jarvis.mac.osa_error import OsaError

MARK = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
if(a[3]){m.readStatus=(a[3]==="true");}
if(a[4]){m.flaggedStatus=(a[4]==="true");}
if(a[5]){m.flagIndex=parseInt(a[5]);}
if(a[6]){m.junkMailStatus=(a[6]==="true");}
if(a[7]){m.backgroundColor=a[7];}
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
const msg=outgoing(mail,a,false);mail.save(msg);return String(msg.id())}"""

DRAFTS = """function run(a){const mail=Application("com.apple.mail");
return JSON.stringify(mail.outgoingMessages().map(function(m){return {id:m.id(),
subject:m.subject(),to:m.toRecipients().map(function(r){return r.address()})}}))}"""

DRAFT = FIND_DRAFT + """function run(a){const mail=Application("com.apple.mail");
const m=draft(mail,a[0]);
return JSON.stringify({id:m.id(),sender:m.sender(),subject:m.subject(),
body:m.content(),to:m.toRecipients.address(),cc:m.ccRecipients.address(),
bcc:m.bccRecipients.address(),attachments:m.content.attachments.length})}"""

DISCARD = FIND_DRAFT + """function run(a){const mail=Application("com.apple.mail");
draft(mail,a[0]).close({saving:"no"});return "ok"}"""

HIDE_SAVE = FIND_DRAFT + """function run(a){const mail=Application("com.apple.mail");
const m=draft(mail,a[0]);mail.save(m);m.visible=false;return "ok"}"""

EDIT_DRAFT = FIND_DRAFT + """function run(a){const mail=Application("com.apple.mail");
const m=draft(mail,a[0]);const f=JSON.parse(a[1]);
if("subject" in f){m.subject=f.subject;}
if("body" in f){m.content=f.body;}
if("from" in f){m.sender=f.from;}
if("signature" in f){m.messageSignature=mail.signatures.byName(f.signature);}
const kinds={to:["toRecipients","ToRecipient"],cc:["ccRecipients","CcRecipient"],
bcc:["bccRecipients","BccRecipient"]};
for(const k in kinds){if(!(k in f)){continue;}const list=m[kinds[k][0]];
for(let i=list.length-1;i>=0;i--){mail.delete(list[i]);}
for(let i=0;i<f[k].length;i++){list.push(mail[kinds[k][1]]({address:f[k][i]}));}}
const files=JSON.parse(a[2]);
for(let i=0;i<files.length;i++){m.content.attachments.push(
mail.Attachment({fileName:files[i]}),
{at:m.content.paragraphs[m.content.paragraphs.length-1]});}
mail.save(m);return "ok"}"""

REPLY_DRAFT = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.reply(m,{openingWindow:true,replyToAll:(a[3]==="true")});
return String(r.id())}"""

FORWARD_DRAFT = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.forward(m,{openingWindow:true});const to=JSON.parse(a[3]);
for(let i=0;i<to.length;i++){r.toRecipients.push(mail.ToRecipient({address:to[i]}));}
return String(r.id())}"""

FOCUS_BODY = """function run(a){const p=Application("System Events").processes.byName("Mail");
const all=p.attributes.byName("AXFocusedWindow").value().entireContents();
for(let i=0;i<all.length;i++){try{if(all[i].role()==="AXWebArea"
&&all[i].description()==="message body"){all[i].focused=true;return "ok"}}catch(e){}}
throw new Error("NO_BODY")}"""

ATTACHMENT_NAMES = LOCATE + """function run(a){const mail=Application("com.apple.mail");
return JSON.stringify(message(box(mail,a[0],a[1]),a[2]).mailAttachments.name())}"""

SAVE_ATTACHMENTS = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const files=message(box(mail,a[0],a[1]),a[2]).mailAttachments();const paths=JSON.parse(a[3]);
for(let i=0;i<paths.length;i++){mail.save(files[i],{in:Path(paths[i])});}return "ok"}"""

CHECK = """function run(a){const mail=Application("com.apple.mail");
if(!a[0]){mail.checkForNewMail();return "ok"}
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
if(a[1]==="true"){mail.synchronize({with:acc});}else{mail.checkForNewMail({for:acc});}
return "ok"}"""

ADD_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
acc.mailboxes.push(mail.Mailbox({name:a[1]}));return "ok"}"""

RENAME_MAILBOX = LOCATE + """function run(a){const mail=Application("com.apple.mail");
box(mail,a[0],a[1]).name=a[2];return "ok"}"""

MOVE_MAILBOX = LOCATE + TO_BOX + """function run(a){const mail=Application("com.apple.mail");
mail.move(box(mail,a[0],a[1]),{to:toBox(mail,a[3],a[4])});return "ok"}"""

IMPORT_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
mail.importMailMailbox({at:Path(a[0])});return "ok"}"""

FLAG_COLORS = {
    "red": 0,
    "orange": 1,
    "yellow": 2,
    "green": 3,
    "blue": 4,
    "purple": 5,
    "gray": 6,
}

BACKGROUND_COLORS = ("blue", "gray", "green", "orange", "purple", "red", "yellow", "none")


class MailEditor:
    """Marks, files, copies and moves Mail messages, manages mailboxes, drafts and attachments.

    Every call starts a closed Mail hidden and gives the front back to the app that held it;
    `reply_draft` and `forward_draft` keep Mail's window up until `finish_window` runs.
    `mark(message_id, account, mailbox, read, flagged, flag_color, junk, color)` sets each state
    given and returns a line naming the changes; `flag_color` is one of `FLAG_COLORS` and `color`
    one of `BACKGROUND_COLORS`. `move(message_id, account, mailbox, to_account, to_mailbox)`
    files one message in another mailbox; `copy` copies one message into another mailbox.
    `is_trash(to_account, to_mailbox)` tells whether a destination is a trash mailbox.
    `check(account, sync)` asks Mail for new mail, or synchronizes one account.
    `add_mailbox(account, name)`, `rename_mailbox`, `move_mailbox` and `import_mailbox` create,
    rename, move and import mailboxes. `compose(to, cc, bcc, subject, body, sender, attachments,
    signature)` saves a new message, filled in, in Drafts in the background for the owner to open
    and send himself; `reply_draft` and `forward_draft` open Mail's reply or forward window of a
    message, and `finish_window(draft_id)` saves that draft in Drafts, hides its window and
    gives the front back to the app that held it before the window opened. `edit_draft` changes
    an open draft and saves it. The four that make a draft return its id with a line naming it.
    `draft(draft_id)` reads one open draft, `drafts()` lists the open drafts and
    `discard(draft_id)` closes one without saving it.
    `save_attachments` saves a message's attachments into a folder.
    """

    def __init__(self, app: MailApp, keeper: FocusKeeper):
        self._app = app
        self._keeper = keeper
        self._fronts: dict[int, tuple[int, str] | None] = {}

    async def mark(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        read: bool | None = None,
        flagged: bool | None = None,
        flag_color: str | None = None,
        junk: bool | None = None,
        color: str | None = None,
    ) -> str:
        """Sets the read, flagged, flag colour, junk and background colour given; returns a line."""
        await self._ask(
            MARK,
            account,
            mailbox,
            str(message_id),
            _flag(read),
            _flag(flagged),
            "" if flag_color is None else str(FLAG_COLORS[flag_color]),
            _flag(junk),
            color or "",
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
        if color is not None:
            changes.append(f"background {color}")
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

    async def check(self, account: str = "", sync: bool = False) -> str:
        """Asks Mail for new mail, or synchronizes one account, and returns a line."""
        await self._ask(CHECK, account, _flag(sync))
        if sync:
            return f"Mail is synchronizing {account} with its server."
        return f"Mail is checking {account or 'every account'} for new mail."

    async def add_mailbox(self, account: str, name: str) -> str:
        """Creates a mailbox in an account and returns a line naming it."""
        await self._ask(ADD_MAILBOX, account, name)
        return f"Added the mailbox {name} to {account}."

    async def rename_mailbox(self, account: str, name: str, new_name: str) -> str:
        """Renames a mailbox of an account and returns a line naming both names."""
        await self._ask(RENAME_MAILBOX, account, name, new_name)
        return f"Renamed the mailbox {name} of {account} to {new_name}."

    async def move_mailbox(
        self, account: str, name: str, to_account: str, to_mailbox: str
    ) -> str:
        """Moves a mailbox into another mailbox and returns a line naming where it went."""
        await self._ask(MOVE_MAILBOX, account, name, "", to_account, to_mailbox)
        return f"Moved the mailbox {name} of {account} into {to_account}/{to_mailbox}."

    async def import_mailbox(self, path: str) -> str:
        """Imports a Mail mailbox folder or mbox file and returns a line naming it."""
        await self._ask(IMPORT_MAILBOX, path)
        return f"Imported {path}; Mail files it under On My Mac, Import."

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
    ) -> tuple[int, str]:
        """Saves a filled-in draft in Drafts and returns its id and a line naming it."""
        draft_id = await self._ask(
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
        return int(draft_id), await self._opened(int(draft_id))

    async def reply_draft(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        reply_all: bool,
    ) -> tuple[int, str]:
        """Opens Mail's reply to one message in a window, the original quoted."""
        draft_id = await self._open_window(
            REPLY_DRAFT, account, mailbox, str(message_id), _flag(reply_all)
        )
        return draft_id, await self._opened(draft_id)

    async def forward_draft(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        to: list[str],
    ) -> tuple[int, str]:
        """Opens Mail's forward of one message to `to` in a window, the original below."""
        draft_id = await self._open_window(
            FORWARD_DRAFT, account, mailbox, str(message_id), json.dumps(to)
        )
        return draft_id, await self._opened(draft_id)

    async def finish_window(self, draft_id: int) -> None:
        """Saves a reply or forward draft in Drafts and hides its window.

        The front returns to the app that held it before the window opened.
        """
        before = self._fronts.pop(draft_id, None)
        try:
            await self._app.ask(HIDE_SAVE, str(draft_id))
        finally:
            await self._keeper.restore(before, BUNDLE)

    async def focus_body(self):
        """Puts the caret in the message body of the Mail window in front, through Accessibility."""
        await self._app.ask(FOCUS_BODY)

    async def edit_draft(
        self,
        draft_id: int,
        fields: dict[str, Any],
        attachments: list[str],
    ) -> str:
        """Changes an open draft, saves it and returns a line naming it.

        `fields` holds the parts that change: `subject`, `body`, `from`, `signature`, and
        `to`, `cc` and `bcc`, each list replacing the draft's recipients of that kind.
        `attachments` adds files to the draft.
        """
        await self._ask(EDIT_DRAFT, str(draft_id), json.dumps(fields), json.dumps(attachments))
        return await self._opened(draft_id)

    async def draft(self, draft_id: int) -> dict[str, Any]:
        """Returns an open draft's sender, recipients, subject, body and attachment count.

        The keys are `sender`, `to`, `cc`, `bcc`, `subject`, `body` and `attachments`, the
        count being the one fact about attachments Mail's scripting gives.
        """
        await self._app.start()
        return json.loads(await self._app.ask(DRAFT, str(draft_id)))

    async def drafts(self) -> list[dict[str, Any]]:
        """Returns the open drafts, each with its `id`, `subject` and `to` addresses."""
        await self._app.start()
        return json.loads(await self._app.ask(DRAFTS))

    async def discard(self, draft_id: int) -> str:
        """Closes the open draft without saving it and returns a line naming it."""
        await self._app.start()
        await self._app.ask(DISCARD, str(draft_id))
        return f"Discarded the draft draft:{draft_id}."

    async def save_attachments(
        self, message_id: int, account: str, mailbox: str, folder: str
    ) -> list[str]:
        """Saves every attachment of one message into `folder` and returns the saved paths.

        Each file keeps its name; a name already taken in the folder gets a number before its
        ending, and the file there stays as it is.
        """
        names = json.loads(await self._ask(ATTACHMENT_NAMES, account, mailbox, str(message_id)))
        paths: list[str] = []
        for name in names:
            paths.append(_free(folder, name, paths))
        if paths:
            await self._ask(
                SAVE_ATTACHMENTS, account, mailbox, str(message_id), json.dumps(paths)
            )
        return paths

    async def _open_window(self, script: str, *args: str) -> int:
        before = await self._keeper.front()
        await self._app.start()
        draft_id = int(await self._app.ask_loaded(script, *args))
        self._fronts[draft_id] = before
        return draft_id

    async def _opened(self, draft_id: int) -> str:
        draft = await self.draft(draft_id)
        return (
            f"The draft draft:{draft_id} «{draft['subject']}» to "
            f"{', '.join(draft['to']) or 'nobody yet'} is saved in Drafts for the owner to "
            "open, finish and send."
        )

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


def _free(folder: str, name: str, taken: list[str]) -> str:
    base = Path(name).name
    if base in ("", ".", ".."):
        base = "attachment"
    stem, suffix = Path(base).stem, Path(base).suffix
    path = os.path.join(folder, base)
    number = 2
    while os.path.exists(path) or path in taken:
        path = os.path.join(folder, f"{stem} {number}{suffix}")
        number += 1
    return path
