import json

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, FIND_DRAFT, LOCATE, OUTGOING, MailApp

SEND = OUTGOING + """function run(a){const mail=Application("com.apple.mail");
const msg=outgoing(mail,a,false);
if(!String(msg.content()).replace(/\\uFFFC/g,"").startsWith(a[4])){msg.close({saving:"no"});
throw new Error("TEXT_NOT_SET");}
msg.send();return "ok"}"""

SETTLE = """function settle(r,text){r.content=text;
if(!String(r.content()).replace(/\\uFFFC/g,"").startsWith(text)){r.close({saving:"no"});
throw new Error("TEXT_NOT_SET");}}
"""

REPLY_SEND = LOCATE + SETTLE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.reply(m,{openingWindow:false,replyToAll:(a[4]==="true")});
settle(r,a[3]);r.send();return "ok"}"""

FORWARD_SEND = LOCATE + SETTLE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.forward(m,{openingWindow:false});settle(r,a[3]);const to=JSON.parse(a[4]);
for(let i=0;i<to.length;i++){r.toRecipients.push(mail.ToRecipient({address:to[i]}));}
const files=JSON.parse(a[5]);
for(let i=0;i<files.length;i++){r.content.attachments.push(
mail.Attachment({fileName:Path(files[i])}),
{at:r.content.paragraphs[r.content.paragraphs.length-1]});}
r.send();return "ok"}"""

REDIRECT = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.redirect(m,{openingWindow:false});const to=JSON.parse(a[3]);
for(let i=0;i<to.length;i++){r.toRecipients.push(mail.ToRecipient({address:to[i]}));}
r.send();return "ok"}"""

SEND_DRAFT = FIND_DRAFT + """function run(a){const mail=Application("com.apple.mail");
draft(mail,a[0]).send();return "ok"}"""

TRASH = LOCATE + """function run(a){const mail=Application("com.apple.mail");
mail.delete(message(box(mail,a[0],a[1]),a[2]));return "ok"}"""

DELETE_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
const b=acc.mailboxes.byName(a[1]);if(!b.exists())throw new Error("NO_MAILBOX");
mail.delete(b);return "ok"}"""


class MailSender:
    """Sends, replies to, forwards, redirects and trashes mail, sends drafts, deletes mailboxes.

    Every method starts a closed Mail hidden, gives the front back to the app that held it, and
    ends within `timeout_s` seconds (`automation.mail_timeout_s`); each runs one fixed script from
    this module through `MailApp`, and the addresses and the message text reach the script as
    argv. Each method answers one line naming what it did. These calls belong inside a staged
    action's run. `send` reads the new message's text back, attachment marks set aside, and
    sends only when it begins with the approved body; any other read-back closes the message
    unsent and raises `ValueError` saying so. `reply` and `forward` run Mail's own reply and
    forward, which keep the thread headers: the given text becomes the whole content before
    any read of it, is read back the same way before the send, and a forward then takes its
    recipients and the attachment files given.
    """

    def __init__(self, app: MailApp, keeper: FocusKeeper, timeout_s: float):
        self._app = app
        self._keeper = keeper
        self._timeout_s = timeout_s

    async def send(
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
        """Sends one message and returns a line naming its recipients."""
        await self._ask(
            SEND,
            json.dumps(to),
            json.dumps(cc),
            json.dumps(bcc),
            subject,
            body,
            sender,
            json.dumps(attachments or []),
            signature,
        )
        return f"sent to {', '.join(to)}"

    async def reply(
        self, message_id: int, account: str, mailbox: str, text: str, reply_all: bool
    ) -> str:
        """Sends Mail's reply to one message with `text` as its whole content."""
        await self._ask(
            REPLY_SEND, account, mailbox, str(message_id), text, "true" if reply_all else "false"
        )
        return f"Replied to message {message_id}."

    async def forward(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        to: list[str],
        text: str,
        attachments: list[str],
    ) -> str:
        """Sends Mail's forward of one message with `text` as its content and `attachments`."""
        await self._ask(
            FORWARD_SEND,
            account,
            mailbox,
            str(message_id),
            text,
            json.dumps(to),
            json.dumps(attachments),
        )
        return f"Forwarded message {message_id} to {', '.join(to)}."

    async def redirect(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Redirects one message, its original sender kept, and returns a line naming them."""
        await self._ask(REDIRECT, account, mailbox, str(message_id), json.dumps(to))
        return f"Redirected message {message_id} to {', '.join(to)}."

    async def send_draft(self, draft_id: int) -> str:
        """Sends an open draft and returns a line naming it."""
        await self._ask(SEND_DRAFT, str(draft_id))
        return f"Sent the draft draft:{draft_id}."

    async def trash(self, message_id: int, account: str, mailbox: str) -> str:
        """Moves one message to the Trash and returns a line naming it."""
        await self._ask(TRASH, account, mailbox, str(message_id))
        return f"Moved message {message_id} to the Trash."

    async def delete_mailbox(self, account: str, name: str) -> str:
        """Deletes a mailbox from an account and returns a line naming it."""
        await self._ask(DELETE_MAILBOX, account, name)
        return f"Deleted the mailbox {name} from {account}."

    async def _ask(self, script: str, *args: str) -> str:
        before = await self._keeper.front()
        try:
            await self._app.start()
            return await self._app.ask(script, *args, timeout_s=self._timeout_s)
        finally:
            await self._keeper.restore(before, BUNDLE)
