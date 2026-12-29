import json
from typing import Any

from jarvis.mac.mail.draft_args import NewDraft
from jarvis.mac.mail.mail_app import LOCATE, TIMEOUT_S, MailApp
from jarvis.mac.osa_error import OsaError

FIND_DRAFT = """function draft(mail,pos,subject){const i=parseInt(pos)-1;
const all=mail.outgoingMessages;const subs=[];
for(let j=0;j<all.length;j++){subs.push(all[j].subject())}
const none=function(){return new Error(
"JARVIS:No open draft has that position and subject; mail_drafts lists them.")};
if(i<0||i>=subs.length)throw none();
if(subs[i]!==subject)throw none();
if(subs.filter(function(s){return s===subject}).length>1)throw new Error(
"JARVIS:Two open drafts are titled «"+subject+"»; close or retitle one.");
return all[i]}
"""

SAVED_DRAFTS = """function savedDrafts(mail){const ms=mail.draftsMailbox.messages;
const ids=ms.id();const subs=ms.subject();const out=[];
for(let j=0;j<ids.length;j++){out.push({id:ids[j],subject:subs[j]})}return out}
function savedDraft(mail,id){const ms=mail.draftsMailbox.messages.whose({id:id})();
if(ms.length!==1)throw new Error("JARVIS:No saved draft has that id; mail_drafts lists them.");
return ms[0]}
"""

OUTGOING = """function outgoing(mail,a,visible){
const msg=mail.OutgoingMessage({subject:a[3],visible:visible});
mail.outgoingMessages.push(msg);
const to=JSON.parse(a[0]);for(let i=0;i<to.length;i++){
msg.toRecipients.push(mail.ToRecipient({address:to[i]}));}
const cc=JSON.parse(a[1]);for(let i=0;i<cc.length;i++){
msg.ccRecipients.push(mail.CcRecipient({address:cc[i]}));}
const bcc=JSON.parse(a[2]);for(let i=0;i<bcc.length;i++){
msg.bccRecipients.push(mail.BccRecipient({address:bcc[i]}));}
if(a[5]){msg.sender=a[5];}
if(a[7]){msg.messageSignature=mail.signatures.byName(a[7]);}
const files=JSON.parse(a[6]);
for(let i=0;i<files.length;i++){msg.content.attachments.push(
mail.Attachment({fileName:files[i]}));}
return msg}
"""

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
if(id===null)throw new Error("JARVIS:Mail gave the draft no saved copy to read; nothing was sent.");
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
if(saved.subject()!==a[1])throw new Error("JARVIS:Saved draft id:"+a[2]+
" is not a copy of «"+a[1]+"»; nothing was discarded.");
mail.delete(saved);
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
if(wins.length===0)throw new Error(
"JARVIS:No Mail window is titled «"+a[0]+"»; nothing was pasted.");
wins[0].actions.byName("AXRaise").perform();delay(0.2);
const front=p.attributes.byName("AXFocusedWindow").value();
const wrong=function(){return new Error(
"JARVIS:The Mail window in front is not «"+a[0]+"»; nothing was pasted.")};
if(front.name()!==a[0])throw wrong();
const all=front.entireContents();let body=null;let to=false;
for(let i=0;i<all.length;i++){try{const role=all[i].role();const d=all[i].description();
if(role==="AXWebArea"&&d==="message body"&&body===null)body=all[i];
if(role==="AXButton"&&d==="Send")to=true;}catch(e){}}
if(!to)throw wrong();
if(body===null)throw new Error(
"JARVIS:The Mail window «"+a[0]+"» shows no message body; nothing was pasted.");
body.focused=true;return "ok"}"""

SEND_DRAFT = (
    FIND_DRAFT
    + """function run(a){const mail=Application("com.apple.mail");
draft(mail,a[0],a[1]).send();return "ok"}"""
)


class MailDrafts:
    """Mail's drafts: opened, saved, discarded, listed, deleted and sent.

    An open draft is addressed by its position in Mail's list and its subject, a saved one by
    its message id. The three opening calls leave Mail's window in front.
    """

    def __init__(self, app: MailApp):
        self._app = app

    async def open_draft(self, new: NewDraft, attachments: list[str]) -> int:
        """Opens a new message in a Mail window in front and returns its `draft:` position.

        The message has no body until text is pasted into it.

        Args:
            new: Its recipients, subject, sender and signature.
            attachments: The real paths of the files attached.

        Raises:
            ValueError: An open draft already holds the subject.
        """
        opened = await self._open(
            OPEN_DRAFT,
            json.dumps(new.to),
            json.dumps(new.cc),
            json.dumps(new.bcc),
            new.subject,
            "",
            new.sender,
            json.dumps(attachments),
            new.signature,
        )
        return opened["draft"]

    async def open_reply(self, message_id: int, account: str, mailbox: str, reply_all: bool) -> str:
        """Opens Mail's reply to one message in a window in front, the original quoted."""
        opened = await self._open(
            OPEN_REPLY, account, mailbox, str(message_id), "true" if reply_all else "false"
        )
        return opened_line(opened["draft"], opened["subject"])

    async def open_forward(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Opens Mail's forward of one message to `to` in a window in front, the original below."""
        opened = await self._open(OPEN_FORWARD, account, mailbox, str(message_id), json.dumps(to))
        return opened_line(opened["draft"], opened["subject"])

    async def check_draft(self, draft: int, subject: str):
        """Raises `ValueError` unless the open draft at `draft` has the subject `subject`."""
        await self._run(CHECK_DRAFT, str(draft), subject)

    async def focus_body(self, subject: str):
        """Raises the Mail window titled `subject` and puts the caret in its message body.

        Raises:
            ValueError: The window in front afterwards has another title or no body.
        """
        await self._app.run(FOCUS_BODY, subject)

    async def draft(self, draft: int, subject: str, previous: int | None = None) -> dict[str, Any]:
        """Saves an open draft in Drafts, keeping its window open, and returns it for a send.

        The keys are `id`, the saved copy's message id, `sender`, `to`, `cc`, `bcc`, `subject`,
        `body`, read from the saved copy's content, and `attachments`, the count being the one
        fact about attachments Mail's scripting gives.

        Args:
            draft: The draft's position.
            subject: Its subject.
            previous: The copy id a send's preview named, read when Mail saves over that copy
                and gives no new one.

        Raises:
            ValueError: Mail gives no saved copy to read.
        """
        earlier = "" if previous is None else str(previous)
        return json.loads(await self._run(DRAFT, str(draft), subject, earlier))

    async def drafts(self) -> dict[str, list[dict[str, Any]]]:
        """Returns the open drafts under `open` and the saved drafts under `saved`.

        An open draft holds its `draft` position, `subject`, `to` addresses and the start of its
        `body`; a saved draft holds its message `id`, `account`, `subject`, `to` addresses and
        `date`, Unix seconds.
        """
        return json.loads(await self._run(LIST_DRAFTS))

    async def save_draft(self, draft: int, subject: str) -> str:
        """Saves an open draft in Drafts, closes its window and returns a line naming the copy.

        The window closes only when Mail confirms the saved copy; without one, the reply says the
        draft stays open.
        """
        saved = json.loads(await self._run(SAVE_DRAFT, str(draft), subject))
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
        """Closes an open draft without saving it and returns a line naming it.

        Args:
            draft: The draft's position.
            subject: Its subject.
            message_id: A saved copy of it, deleted with it.

        Raises:
            ValueError: The saved copy has another subject; nothing is closed.
        """
        copy = "" if message_id is None else str(message_id)
        closed = json.loads(await self._run(DISCARD_DRAFT, str(draft), subject, copy))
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
        await self._run(DELETE_DRAFT, str(message_id))
        return f"Deleted the saved draft id:{message_id}."

    async def send_draft(self, draft: int, subject: str) -> str:
        """Sends the open draft at position `draft` whose subject is `subject`; returns a line."""
        await self._app.ask(SEND_DRAFT, str(draft), subject, timeout_s=TIMEOUT_S)
        return f"Sent the draft draft:{draft} «{subject}»."

    async def _open(self, script: str, *args: str) -> dict[str, Any]:
        try:
            opened = json.loads(await self._run(script, *args))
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

    async def _run(self, script: str, *args: str) -> str:
        # Outside a visit: a draft's window is in front for the owner, and the front stays.
        await self._app.start()
        return await self._app.run(script, *args)


def opened_line(draft: int, subject: str) -> str:
    """Returns the line that says a draft window opened."""
    return f"Opened the draft draft:{draft} «{subject}» in Mail's window in front."
