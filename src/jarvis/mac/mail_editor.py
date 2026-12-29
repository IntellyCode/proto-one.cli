import json
import os
from pathlib import Path
from typing import Any

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import (
    BUNDLE,
    FIND_DRAFT,
    LOCATE,
    OUTGOING,
    SAVED_DRAFTS,
    MailApp,
)
from jarvis.mac.osa_error import OsaError

MARK = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
if(a[3]){m.readStatus=(a[3]==="true");}
if(a[4]){m.flaggedStatus=(a[4]==="true");}
if(a[5]){m.flagIndex=parseInt(a[5]);}
if(a[6]){m.junkMailStatus=(a[6]==="true");}
if(a[7]){m.backgroundColor=a[7];}
return "ok"}"""
)

TO_BOX = """function toBox(mail,acc,name){const special={inbox:"inbox",sent:"sentMailbox",
drafts:"draftsMailbox",trash:"trashMailbox",junk:"junkMailbox"};
if(!acc){const k=special[name.toLowerCase()];if(!k)throw new Error("NO_TO_MAILBOX");
return mail[k];}
const a=mail.accounts.byName(acc);if(!a.exists())throw new Error("NO_TO_ACCOUNT");
const b=a.mailboxes.byName(name);if(!b.exists())throw new Error("NO_TO_MAILBOX");return b;}
"""

TRASH_NAMES = {"trash", "deleted messages", "deleted items", "bin"}

IS_TRASH = (
    TO_BOX
    + """function run(a){const mail=Application("com.apple.mail");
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
)

MOVE = (
    LOCATE
    + TO_BOX
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);mail.move(m,{to:toBox(mail,a[3],a[4])});return "ok"}"""
)

COPY = (
    LOCATE
    + TO_BOX
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
mail.duplicate(m,{to:toBox(mail,a[3],a[4])});return "ok"}"""
)

OPENED = """function opened(mail,m){return JSON.stringify({draft:mail.outgoingMessages.length,
subject:m.subject()})}
"""

TWIN = """function twin(mail,subject){const all=mail.outgoingMessages;
for(let i=0;i<all.length;i++){if(all[i].subject()===subject)return i+1}return null}
"""

OPEN_DRAFT = (
    OUTGOING
    + OPENED
    + TWIN
    + """function run(a){const mail=Application("com.apple.mail");
const at=twin(mail,a[3]);if(at!==null)return JSON.stringify({twin:a[3],draft:at});
return opened(mail,outgoing(mail,a,true))}"""
)

UNIQUE = """function unique(mail,m,before){const subject=m.subject();
const all=mail.outgoingMessages;let same=0;
for(let i=0;i<all.length;i++){if(all[i].subject()===subject)same++;}
if(same-(all.length>before?1:0)>0){mail.delete(m);
const rest=mail.outgoingMessages;let at=null;
for(let i=0;i<rest.length;i++){if(rest[i].subject()===subject){at=i+1;break}}
return JSON.stringify({twin:subject,draft:at})}
return opened(mail,m)}
"""

OPEN_REPLY = (
    LOCATE
    + OPENED
    + UNIQUE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);const before=mail.outgoingMessages.length;
const r=mail.reply(m,{openingWindow:true,replyToAll:(a[3]==="true")});
return unique(mail,r,before)}"""
)

OPEN_FORWARD = (
    LOCATE
    + OPENED
    + UNIQUE
    + """function run(a){
const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);const before=mail.outgoingMessages.length;
const r=mail.forward(m,{openingWindow:true});const to=JSON.parse(a[3]);
for(let i=0;i<to.length;i++){r.toRecipients.push(mail.ToRecipient({address:to[i]}));}
return unique(mail,r,before)}"""
)

CHECK_DRAFT = (
    FIND_DRAFT
    + """function run(a){const mail=Application("com.apple.mail");
draft(mail,a[0],a[1]);return "ok"}"""
)

DRAFT = (
    FIND_DRAFT
    + SAVED_DRAFTS
    + """function run(a){const mail=Application("com.apple.mail");
const m=draft(mail,a[0],a[1]);const before=savedDrafts(mail).map(function(s){return s.id});
mail.save(m);let fresh=[];
for(let t=0;t<20&&fresh.length===0;t++){delay(0.25);
fresh=savedDrafts(mail).filter(function(s){return before.indexOf(s.id)<0&&s.subject===a[1]});}
let id=null;
if(fresh.length===1){id=fresh[0].id;}
else if(fresh.length===0&&a[2]&&savedDrafts(mail).some(function(s){return s.id===parseInt(a[2])}))
{id=parseInt(a[2]);}
if(id===null)throw new Error("NO_SAVED_COPY");
const copy=savedDraft(mail,id);
return JSON.stringify({id:id,sender:m.sender(),subject:m.subject(),body:copy.content(),
to:m.toRecipients.address(),cc:m.ccRecipients.address(),bcc:m.bccRecipients.address(),
attachments:m.content.attachments.length})}"""
)

SAVE_DRAFT = (
    FIND_DRAFT
    + SAVED_DRAFTS
    + """function run(a){
const mail=Application("com.apple.mail");
const m=draft(mail,a[0],a[1]);const before=savedDrafts(mail).map(function(s){return s.id});
mail.save(m);let fresh=[];
for(let t=0;t<20&&fresh.length===0;t++){delay(0.25);
fresh=savedDrafts(mail).filter(function(s){return before.indexOf(s.id)<0&&s.subject===a[1]});}
if(fresh.length!==1)return JSON.stringify({id:null,open:true});
const id=fresh[0].id;
try{mail.delete(m)}catch(e){return JSON.stringify({id:id,open:true})}
return JSON.stringify({id:id,open:false})}"""
)

DISCARD_DRAFT = (
    FIND_DRAFT
    + SAVED_DRAFTS
    + """function run(a){
const mail=Application("com.apple.mail");
const m=draft(mail,a[0],a[1]);
if(a[2]){const saved=savedDraft(mail,parseInt(a[2]));
if(saved.subject()!==a[1])throw new Error("NOT_OWNED");mail.delete(saved);
try{mail.delete(m)}catch(e){return JSON.stringify({open:true})}}
else{mail.delete(m)}
return JSON.stringify({open:false})}"""
)

DELETE_DRAFT = (
    SAVED_DRAFTS
    + """function run(a){const mail=Application("com.apple.mail");
mail.delete(savedDraft(mail,parseInt(a[0])));return "ok"}"""
)

LIST_DRAFTS = """function run(a){const mail=Application("com.apple.mail");
const open=[];const all=mail.outgoingMessages();
for(let i=0;i<all.length;i++){open.push({draft:i+1,subject:all[i].subject(),
to:all[i].toRecipients().map(function(r){return r.address()}),
body:String(all[i].content()).slice(0,120)})}
const saved=[];const ms=mail.draftsMailbox.messages();
for(let j=0;j<ms.length;j++){let acc="";try{acc=ms[j].mailbox().account().name()}catch(e){}
saved.push({id:ms[j].id(),account:acc,subject:ms[j].subject(),
to:ms[j].toRecipients().map(function(r){return r.address()}),
date:Math.floor(ms[j].dateSent().getTime()/1000)})}
return JSON.stringify({open:open,saved:saved})}"""

FOCUS_BODY = """function run(a){const p=Application("System Events").processes.byName("Mail");
Application("com.apple.mail").activate();delay(0.2);
const wins=p.windows.whose({name:a[0]});
if(wins.length===0)throw new Error("NO_COMPOSE_WINDOW");
wins[0].actions.byName("AXRaise").perform();delay(0.2);
const front=p.attributes.byName("AXFocusedWindow").value();
if(front.name()!==a[0])throw new Error("WRONG_COMPOSE_WINDOW");
const all=front.entireContents();let body=null;let to=false;
for(let i=0;i<all.length;i++){try{const role=all[i].role();const d=all[i].description();
if(role==="AXWebArea"&&d==="message body"&&body===null)body=all[i];
if(role==="AXButton"&&d==="Send")to=true;}catch(e){}}
if(!to)throw new Error("WRONG_COMPOSE_WINDOW");
if(body===null)throw new Error("NO_BODY");
body.focused=true;return "ok"}"""

ATTACHMENT_NAMES = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
return JSON.stringify(message(box(mail,a[0],a[1]),a[2]).mailAttachments.name())}"""
)

SAVE_ATTACHMENTS = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const files=message(box(mail,a[0],a[1]),a[2]).mailAttachments();const paths=JSON.parse(a[3]);
for(let i=0;i<paths.length;i++){mail.save(files[i],{in:Path(paths[i])});}return "ok"}"""
)

CHECK = """function run(a){const mail=Application("com.apple.mail");
if(!a[0]){mail.checkForNewMail();return "ok"}
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
if(a[1]==="true"){mail.synchronize({with:acc});}else{mail.checkForNewMail({for:acc});}
return "ok"}"""

ADD_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
acc.mailboxes.push(mail.Mailbox({name:a[1]}));return "ok"}"""

RENAME_MAILBOX = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
box(mail,a[0],a[1]).name=a[2];return "ok"}"""
)

MOVE_MAILBOX = (
    LOCATE
    + TO_BOX
    + """function run(a){const mail=Application("com.apple.mail");
mail.move(box(mail,a[0],a[1]),{to:toBox(mail,a[3],a[4])});return "ok"}"""
)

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

    Every call starts a closed Mail hidden and gives the front back to the app that held it,
    except `open_draft`, `open_reply` and `open_forward`, which leave Mail's window open in front.
    `mark(message_id, account, mailbox, read, flagged, flag_color, junk, color)` sets each state
    given and returns a line naming the changes; `flag_color` is one of `FLAG_COLORS` and `color`
    one of `BACKGROUND_COLORS`. `move(message_id, account, mailbox, to_account, to_mailbox)`
    files one message in another mailbox; `copy` copies one message into another mailbox.
    `is_trash(to_account, to_mailbox)` tells whether a destination is a trash mailbox.
    `check(account, sync)` asks Mail for new mail, or synchronizes one account.
    `add_mailbox(account, name)`, `rename_mailbox`, `move_mailbox` and `import_mailbox` create,
    rename, move and import mailboxes.
    Drafts are addressed by an open draft's position in Mail's list and its subject, and a saved
    draft by its message id. `open_draft` opens a new message in a window in front and returns
    its position, and refuses a subject that an open draft already holds; `open_reply` and
    `open_forward` open a window and return a line naming its position; `check_draft` checks the
    position and subject and
    `focus_body(subject)` raises the window titled with the subject, checks it is in front and
    puts the caret in its body, so the text reaches it through `CaretTyper`.
    `save_draft` saves an open draft in Drafts and closes it, `discard_draft` closes it unsaved,
    `drafts()` lists the open and the saved drafts, `delete_draft` deletes a saved draft and
    `draft` saves a copy of an open draft, keeps its window open and reads the copy's body for
    a send's read-back.
    `save_attachments` saves a message's attachments into a folder.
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

    async def move_mailbox(self, account: str, name: str, to_account: str, to_mailbox: str) -> str:
        """Moves a mailbox into another mailbox and returns a line naming where it went."""
        await self._ask(MOVE_MAILBOX, account, name, "", to_account, to_mailbox)
        return f"Moved the mailbox {name} of {account} into {to_account}/{to_mailbox}."

    async def import_mailbox(self, path: str) -> str:
        """Imports a Mail mailbox folder or mbox file and returns a line naming it."""
        await self._ask(IMPORT_MAILBOX, path)
        return f"Imported {path}; Mail files it under On My Mac, Import."

    async def open_draft(
        self,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        sender: str = "",
        attachments: list[str] | None = None,
        signature: str = "",
    ) -> int:
        """Opens a new message in a Mail window in front and returns its `draft:` position.

        The message has no body until text is pasted into it.
        """
        opened = await self._open(
            OPEN_DRAFT,
            json.dumps(to),
            json.dumps(cc),
            json.dumps(bcc),
            subject,
            "",
            sender,
            json.dumps(attachments or []),
            signature,
        )
        return opened["draft"]

    async def open_reply(self, message_id: int, account: str, mailbox: str, reply_all: bool) -> str:
        """Opens Mail's reply to one message in a window in front, the original quoted."""
        opened = await self._open(OPEN_REPLY, account, mailbox, str(message_id), _flag(reply_all))
        return opened_line(opened["draft"], opened["subject"])

    async def open_forward(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Opens Mail's forward of one message to `to` in a window in front, the original below."""
        opened = await self._open(OPEN_FORWARD, account, mailbox, str(message_id), json.dumps(to))
        return opened_line(opened["draft"], opened["subject"])

    async def check_draft(self, draft: int, subject: str) -> None:
        """Raises `ValueError` unless the open draft at `draft` has the subject `subject`."""
        await self._app.start()
        await self._app.ask(CHECK_DRAFT, str(draft), subject)

    async def focus_body(self, subject: str):
        """Raises the Mail window titled `subject` and puts the caret in its message body.

        The window in front must be titled `subject` afterwards; otherwise the call raises
        `ValueError` and nothing is pasted.
        """
        await self._app.ask(FOCUS_BODY, subject)

    async def draft(self, draft: int, subject: str, previous: int | None = None) -> dict[str, Any]:
        """Saves an open draft in Drafts, keeping its window open, and returns it for a send.

        The keys are `id`, the saved copy's message id, `sender`, `to`, `cc`, `bcc`, `subject`,
        `body`, read from the saved copy's content, and `attachments`, the count being the one
        fact about attachments Mail's scripting gives. `previous`, the copy id a send's preview
        named, is read when Mail saves over that copy and gives no new one. Raises `ValueError`
        when Mail gives no saved copy to read.
        """
        await self._app.start()
        earlier = "" if previous is None else str(previous)
        return json.loads(await self._app.ask(DRAFT, str(draft), subject, earlier))

    async def drafts(self) -> dict[str, list[dict[str, Any]]]:
        """Returns the open drafts under `open` and the saved drafts under `saved`.

        An open draft holds its `draft` position, `subject`, `to` addresses and the start of its
        `body`; a saved draft holds its message `id`, `account`, `subject`, `to` addresses and
        `date`, Unix seconds.
        """
        await self._app.start()
        return json.loads(await self._app.ask(LIST_DRAFTS))

    async def save_draft(self, draft: int, subject: str) -> str:
        """Saves an open draft in Drafts, closes its window and returns a line naming the copy.

        The window closes only when Mail confirms the saved copy; without one, the reply says the
        draft stays open.
        """
        await self._app.start()
        saved = json.loads(await self._app.ask(SAVE_DRAFT, str(draft), subject))
        if saved["id"] is None:
            return "Mail did not confirm a saved copy; the draft stays open."
        copy = f"in Drafts as id:{saved['id']}"
        if saved["open"]:
            return (
                f"Saved the draft «{subject}» {copy}, but its window is still open: "
                f"draft:{draft} «{subject}» remains open."
            )
        return f"Saved the draft draft:{draft} «{subject}» {copy}; the draft is closed."

    async def discard_draft(self, draft: int, subject: str, message_id: int | None = None) -> str:
        """Closes an open draft without saving it; deletes `message_id` too when given.

        The saved copy is deleted only when its subject equals the draft's subject; otherwise the
        call raises `ValueError` and nothing is closed. When the copy is deleted and the window
        stays open, the reply names the open draft.
        """
        await self._app.start()
        closed = json.loads(
            await self._app.ask(
                DISCARD_DRAFT, str(draft), subject, "" if message_id is None else str(message_id)
            )
        )
        if closed["open"]:
            return (
                f"Deleted the saved copy id:{message_id}, but its window is still open: "
                f"draft:{draft} «{subject}» remains open."
            )
        if message_id is None:
            return f"Discarded the draft draft:{draft} «{subject}»; the draft is closed."
        return (
            f"Discarded the draft draft:{draft} «{subject}» and its saved copy id:{message_id}; "
            "the draft is closed."
        )

    async def delete_draft(self, message_id: int) -> str:
        """Deletes one saved draft from Drafts by its message id and returns a line naming it."""
        await self._app.start()
        await self._app.ask(DELETE_DRAFT, str(message_id))
        return f"Deleted the saved draft id:{message_id}."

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
            await self._ask(SAVE_ATTACHMENTS, account, mailbox, str(message_id), json.dumps(paths))
        return paths

    async def _open(self, script: str, *args: str) -> dict[str, Any]:
        await self._app.start()
        try:
            opened = json.loads(await self._app.ask(script, *args))
        except (OsaError, TimeoutError) as error:
            raise ValueError(
                "Mail did not confirm the new draft; mail_drafts lists what is open."
            ) from error
        if "twin" in opened:
            subject = opened["twin"]
            raise ValueError(
                f"A draft titled «{subject}» is already open as draft:{opened['draft']}."
            )
        return opened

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


def opened_line(draft: int, subject: str) -> str:
    return f"Opened the draft draft:{draft} «{subject}» in Mail's window in front."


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
