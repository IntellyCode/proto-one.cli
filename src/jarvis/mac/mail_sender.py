import json

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, FIND_DRAFT, LOCATE, MailApp

REDIRECT = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
const m=message(box(mail,a[0],a[1]),a[2]);
const r=mail.redirect(m,{openingWindow:false});const to=JSON.parse(a[3]);
for(let i=0;i<to.length;i++){r.toRecipients.push(mail.ToRecipient({address:to[i]}));}
r.send();return "ok"}"""
)

SEND_DRAFT = (
    FIND_DRAFT
    + """function run(a){const mail=Application("com.apple.mail");
draft(mail,a[0],a[1]).send();return "ok"}"""
)

TRASH = (
    LOCATE
    + """function run(a){const mail=Application("com.apple.mail");
mail.delete(message(box(mail,a[0],a[1]),a[2]));return "ok"}"""
)

DELETE_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);if(!acc.exists())throw new Error("NO_ACCOUNT");
const b=acc.mailboxes.byName(a[1]);if(!b.exists())throw new Error("NO_MAILBOX");
mail.delete(b);return "ok"}"""


class MailSender:
    """Sends drafts, redirects and trashes mail, deletes mailboxes.

    Every method starts a closed Mail hidden, gives the front back to the app that held it, and
    ends within `timeout_s` seconds (`automation.mail_timeout_s`); each runs one fixed script from
    this module through `MailApp`, and the arguments reach the script as argv. Each method answers
    one line naming what it did. These calls belong inside a staged action's run. `send_draft`
    sends an open draft by its position and subject.
    """

    def __init__(self, app: MailApp, keeper: FocusKeeper, timeout_s: float):
        self._app = app
        self._keeper = keeper
        self._timeout_s = timeout_s

    async def redirect(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Redirects one message, its original sender kept, and returns a line naming them."""
        await self._ask(REDIRECT, account, mailbox, str(message_id), json.dumps(to))
        return f"Redirected message {message_id} to {', '.join(to)}."

    async def send_draft(self, draft: int, subject: str) -> str:
        """Sends the open draft at position `draft` whose subject is `subject`; returns a line."""
        await self._ask(SEND_DRAFT, str(draft), subject)
        return f"Sent the draft draft:{draft} «{subject}»."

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
