import json

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, LOCATE, OUTGOING, MailApp

SEND = OUTGOING + """function run(a){const mail=Application("com.apple.mail");
outgoing(mail,a,false).send();return "ok"}"""

REPLY_SEND = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.reply(m,{openingWindow:false,replyToAll:(a[4]==="true")});
r.content=a[3]+"\\n\\n"+r.content();r.send();return "ok"}"""

FORWARD = LOCATE + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.forward(m,{openingWindow:false});const to=JSON.parse(a[3]);
for(let i=0;i<to.length;i++){r.toRecipients.push(mail.ToRecipient({address:to[i]}));}
r.content=a[4]+"\\n\\n"+r.content();r.send();return "ok"}"""

TRASH = LOCATE + """function run(a){const mail=Application("com.apple.mail");
mail.delete(message(box(mail,a[0],a[1]),a[2]));return "ok"}"""

DELETE_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
const b=acc.mailboxes.byName(a[1]);if(!b.exists())throw new Error("NO_MAILBOX");
mail.delete(b);return "ok"}"""


class MailSender:
    """Sends, replies to, forwards and trashes Mail messages, and deletes mailboxes.

    Every method starts a closed Mail hidden, gives the front back to the app that held it, and
    ends within `timeout_s` seconds (`automation.mail_timeout_s`); each runs one fixed script from
    this module through `MailApp`, and the addresses and the message text reach the script as
    argv. Each method answers one line naming what it did. These calls belong inside a staged
    action's run.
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
        self, message_id: int, account: str, mailbox: str, body: str, reply_all: bool
    ) -> str:
        """Sends a reply to one message and returns a line naming it."""
        await self._ask(
            REPLY_SEND,
            account,
            mailbox,
            str(message_id),
            body,
            "true" if reply_all else "false",
        )
        return f"Replied to message {message_id}."

    async def forward(
        self, message_id: int, account: str, mailbox: str, to: list[str], body: str
    ) -> str:
        """Forwards one message and returns a line naming the recipients."""
        await self._ask(FORWARD, account, mailbox, str(message_id), json.dumps(to), body)
        return f"Forwarded message {message_id} to {', '.join(to)}."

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
