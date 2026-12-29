import json

from jarvis.mac.mail.mail_app import LOCATE, TIMEOUT_S, TO_BOX, MailApp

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

ACCOUNTS = """function run(a){const mail=Application("com.apple.mail");const out=[];
const n=mail.accounts.length;
for(let i=0;i<n;i++){const acc=mail.accounts[i];const boxes=[];
const c=acc.mailboxes.length;
for(let j=0;j<c;j++){boxes.push({name:acc.mailboxes[j].name(),
unreadCount:acc.mailboxes[j].unreadCount()});}
out.push({name:acc.name(),emailAddresses:acc.emailAddresses(),mailboxes:boxes});}
return JSON.stringify(out)}"""

SIGNATURES = """function run(a){const list=Application("com.apple.mail").signatures;
return JSON.stringify(list.length?list.name():[])}"""

ADDRESSES = (
    'function run(a){return JSON.stringify(Application("com.apple.mail")'
    ".accounts.emailAddresses())}"
)

CHECK = """function run(a){const mail=Application("com.apple.mail");
if(!a[0]){mail.checkForNewMail();return "ok"}
const acc=mail.accounts.byName(a[0]);
if(!acc.exists())throw new Error("JARVIS:No account named "+a[0]+".");
if(a[1]==="true"){mail.synchronize({with:acc});}else{mail.checkForNewMail({for:acc});}
return "ok"}"""

ADD_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);
if(!acc.exists())throw new Error("JARVIS:No account named "+a[0]+".");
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

DELETE_MAILBOX = """function run(a){const mail=Application("com.apple.mail");
const acc=mail.accounts.byName(a[0]);
if(!acc.exists())throw new Error("JARVIS:No account named "+a[0]+".");
const b=acc.mailboxes.byName(a[1]);
if(!b.exists())throw new Error("JARVIS:No mailbox named "+a[1]+" in account "+a[0]+".");
mail.delete(b);return "ok"}"""


class MailMailboxes:
    """Mail's accounts and mailboxes: listed, checked, added, renamed, moved and deleted.

    Every call gives the front back to the app that held it.
    """

    def __init__(self, app: MailApp):
        self._app = app
        self._addresses: set[str] = set()

    async def mailboxes(self) -> list[dict]:
        """Returns each mailbox with its account, name and unread count.

        They are the inbox, sent, junk, trash and drafts mailboxes of all accounts, the On My
        Mac mailboxes and every account's mailboxes.
        """
        return json.loads(await self._app.ask_loaded(MAILBOXES))

    async def accounts(self) -> list[dict]:
        """Returns every account with its addresses and each mailbox's name and unread count."""
        return json.loads(await self._app.ask_loaded(ACCOUNTS))

    async def signatures(self) -> list[str]:
        """Returns the names of Mail's signatures."""
        return json.loads(await self._app.ask_loaded(SIGNATURES))

    async def addresses(self) -> set[str]:
        """Returns the addresses of every Mail account, lower-cased, read once per run."""
        if not self._addresses:
            listed = await self._app.ask(ADDRESSES)
            self._addresses = {
                address.strip().lower() for account in json.loads(listed) for address in account
            }
        return set(self._addresses)

    async def check(self, account: str = "", sync: bool = False) -> str:
        """Asks Mail for new mail, or synchronizes one account, and returns a line."""
        await self._app.ask(CHECK, account, "true" if sync else "false")
        if sync:
            return f"Mail is synchronizing {account} with its server."
        return f"Mail is checking {account or 'every account'} for new mail."

    async def add_mailbox(self, account: str, name: str) -> str:
        """Creates a mailbox in an account and returns a line naming it."""
        await self._app.ask(ADD_MAILBOX, account, name)
        return f"Added the mailbox {name} to {account}."

    async def rename_mailbox(self, account: str, name: str, new_name: str) -> str:
        """Renames a mailbox of an account and returns a line naming both names."""
        await self._app.ask(RENAME_MAILBOX, account, name, new_name)
        return f"Renamed the mailbox {name} of {account} to {new_name}."

    async def move_mailbox(self, account: str, name: str, to_account: str, to_mailbox: str) -> str:
        """Moves a mailbox into another mailbox and returns a line naming where it went."""
        await self._app.ask(MOVE_MAILBOX, account, name, "", to_account, to_mailbox)
        return f"Moved the mailbox {name} of {account} into {to_account}/{to_mailbox}."

    async def import_mailbox(self, path: str) -> str:
        """Imports a Mail mailbox folder or mbox file and returns a line naming it."""
        await self._app.ask(IMPORT_MAILBOX, path)
        return f"Imported {path}; Mail files it under On My Mac, Import."

    async def delete_mailbox(self, account: str, name: str) -> str:
        """Deletes a mailbox from an account and returns a line naming it."""
        await self._app.ask(DELETE_MAILBOX, account, name, timeout_s=TIMEOUT_S)
        return f"Deleted the mailbox {name} from {account}."
