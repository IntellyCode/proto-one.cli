import asyncio
import time
from collections.abc import Callable

from loguru import logger

from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

BUNDLE = "com.apple.mail"
LOADING = ("-1719", "-1728")

LOCATE = """function box(mail,acc,name){const special={inbox:"inbox",sent:"sentMailbox",
drafts:"draftsMailbox",trash:"trashMailbox",junk:"junkMailbox"};
if(!acc){const k=special[name.toLowerCase()];if(!k)throw new Error("NO_MAILBOX");
return mail[k];}
const a=mail.accounts.byName(acc);if(!a.exists())throw new Error("NO_ACCOUNT");
const b=a.mailboxes.byName(name);if(!b.exists())throw new Error("NO_MAILBOX");return b;}
function message(b,id){const m=b.messages.whose({id:parseInt(id)});
if(!m.length)throw new Error("NO_MESSAGE");return m[0];}
"""

FIND_DRAFT = """function draft(mail,id){const m=mail.outgoingMessages.byId(parseInt(id));
if(!m.exists())throw new Error("NO_DRAFT");return m}
"""

OUTGOING = """function outgoing(mail,a,visible){
const msg=mail.OutgoingMessage({subject:a[3],content:a[4],visible:visible});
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
mail.Attachment({fileName:files[i]}),
{at:msg.content.paragraphs[msg.content.paragraphs.length-1]});}
return msg}
"""

_AUTOMATION_MESSAGE = (
    "Automation of Mail for Terminal is off; the owner turns it on in System Settings, "
    "Privacy & Security, Automation."
)
_START_MESSAGE = "Mail is still starting; the read can run again in a moment."


class MailApp:
    """Starts Mail and runs one Mail script, repeating it while Mail loads its inbox.

    `start()` launches a closed Mail hidden and raises `AccessError` when Mail misses its
    deadline. `ask(script, *args)` runs one script with `args` as its argv and answers its
    stdout, one script at a time across every caller of the instance, and each call's timeout
    starts when its script starts; the scripts take the account as their first argv, the
    mailbox as their second and a message id as their third. A script that reports a missing
    account, mailbox or message raises `ValueError` naming the argument; a missing draft, rule,
    signature or LDAP server raises `ValueError` naming the tool that lists them; a refused
    automation raises `AccessError` naming the grant. `ask_loaded(script, *args)` asks again
    every `poll_s` seconds while Mail answers that it is loading its inbox, until the answer
    comes or `timeout_s` seconds pass.
    """

    def __init__(
        self,
        runner: OsaRunner,
        launcher: AppLauncher,
        timeout_s: float,
        poll_s: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._runner = runner
        self._launcher = launcher
        self._timeout_s = timeout_s
        self._poll_s = poll_s
        self._clock = clock
        self._lock = asyncio.Lock()

    async def start(self):
        """Launches a closed Mail hidden and raises `AccessError` when it misses its deadline."""
        if not await self._launcher.ensure(BUNDLE):
            raise AccessError(_START_MESSAGE)

    async def ask(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Runs one Mail script with `args` as its argv and returns its stdout."""
        options = {} if timeout_s is None else {"timeout_s": timeout_s}
        try:
            async with self._lock:
                return await self._runner.jxa(script, *args, **options)
        except OsaError as error:
            if "-1743" in str(error):
                raise AccessError(_AUTOMATION_MESSAGE) from error
            missing = _missing(error, args)
            if missing is not None:
                raise missing from error
            raise

    async def ask_loaded(self, script: str, *args: str) -> str:
        """Runs one Mail script, asking again every `poll_s` seconds while Mail loads its inbox."""
        end = self._clock() + self._timeout_s
        while True:
            try:
                return await self.ask(
                    script, *args, timeout_s=max(end - self._clock(), self._poll_s)
                )
            except OsaError as error:
                if not any(code in str(error) for code in LOADING) or self._clock() >= end:
                    raise
                logger.info("Mail is loading its inbox; reading again")
            await asyncio.sleep(self._poll_s)


def _missing(error: OsaError, args: tuple[str, ...]) -> ValueError | None:
    text = str(error)
    if "NO_TO_ACCOUNT" in text:
        return ValueError(f"No destination account named {args[3]}.")
    if "NO_TO_MAILBOX" in text:
        return ValueError(f"No destination mailbox named {args[4]} in account {args[3]}.")
    if "NO_ACCOUNT" in text:
        return ValueError(f"No account named {args[0]}.")
    if "NO_MAILBOX" in text:
        return ValueError(f"No mailbox named {args[1]} in account {args[0]}.")
    if "NO_MESSAGE" in text:
        return ValueError(f"No message {args[2]} in that mailbox.")
    if "TEXT_NOT_SET" in text:
        return ValueError("Mail kept the approved text out of the message, so it stays unsent.")
    if "RULE_BOX" in text:
        return ValueError(
            "move_message and copy_message name a mailbox Mail holds as account/mailbox; "
            "mail_accounts lists them."
        )
    if "NO_DRAFT" in text:
        return ValueError("No draft of that id is open in Mail; mail_drafts lists them.")
    for kind, op in (("RULE", "rules"), ("SIGNATURE", "signatures"), ("LDAP", "ldap")):
        if f"NO_{kind}" in text:
            return ValueError(
                f"Mail holds no {kind.lower()} of that name; mail_settings op {op} lists them."
            )
    return None
