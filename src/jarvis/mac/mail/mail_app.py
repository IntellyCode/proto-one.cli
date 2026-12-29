import asyncio
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from loguru import logger

from jarvis.mac.app_launcher import POLL_S
from jarvis.mac.osa_error import OsaError
from jarvis.mac.scripted_app import ScriptedApp

LOADING = ("-1719", "-1728")

LOCATE = """function noBox(acc,name){return new Error("JARVIS:No mailbox named "+name+
" in account "+acc+".");}
function find(list,acc,name){const names=list.name();let i=names.indexOf(name);
if(i<0){i=names.map(function(n){return n.toLowerCase()}).indexOf(name.toLowerCase());}
if(i<0)throw noBox(acc,name);return list[i];}
function box(mail,acc,name){if(acc==="On My Mac"){return find(mail.mailboxes,acc,name);}
const special={inbox:"inbox",sent:"sentMailbox",
drafts:"draftsMailbox",trash:"trashMailbox",junk:"junkMailbox"};
if(!acc){const k=special[name.toLowerCase()];if(!k)throw noBox(acc,name);
return mail[k];}
const a=mail.accounts.byName(acc);
if(!a.exists())throw new Error("JARVIS:No account named "+acc+".");
return find(a.mailboxes,acc,name);}
function place(mail,acc,name){
if(name!=="sent"||!acc||acc==="On My Mac"){return box(mail,acc,name);}
const a=mail.accounts.byName(acc);
if(!a.exists())throw new Error("JARVIS:No account named "+acc+".");
try{if(a.sentMailbox.exists()){return a.sentMailbox;}}catch(e){}
const i=a.mailboxes.name().findIndex(function(n){return /^sent/i.test(n)});
if(i<0)throw noBox(acc,name);return a.mailboxes[i];}
function message(mail,acc,name,id){const m=place(mail,acc,name).messages.byId(parseInt(id));
if(!m.exists())throw new Error("JARVIS:No message "+id+" in "+(acc?acc+"/":"")+name+
"; list or search again to see where it is.");return m;}
"""

TO_BOX = """function toBox(mail,acc,name){const special={inbox:"inbox",sent:"sentMailbox",
drafts:"draftsMailbox",trash:"trashMailbox",junk:"junkMailbox"};
const none=function(){return new Error("JARVIS:No destination mailbox named "+name+
" in account "+acc+".")};
if(!acc){const k=special[name.toLowerCase()];if(!k)throw none();
return mail[k];}
const a=mail.accounts.byName(acc);
if(!a.exists())throw new Error("JARVIS:No destination account named "+acc+".");
const b=a.mailboxes.byName(name);if(!b.exists())throw none();return b;}
"""

TIMEOUT_S = 480.0
"""The longest one Mail call takes, in seconds: ten times the measured 48 s."""


class MailApp:
    """Mail, asked one script at a time, its loading inbox waited for.

    `ask` and `ask_loaded` are the whole of a call that runs one script: Mail starts hidden when
    it is closed and the front comes back. A call of several scripts holds them in `visit` and
    runs each with `run` or `run_loaded`. A script whose windows stay in front calls `start` and
    `run`. One script runs at a time across every caller.

    Raises:
        AccessError: Mail misses its start deadline, or macOS refuses the automation.
        ValueError: The script refused with its sentence.
        OsaError: Any other script error.
    """

    def __init__(
        self,
        app: ScriptedApp,
        timeout_s: float = TIMEOUT_S,
        poll_s: float = POLL_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        """Names the app and its limits.

        Args:
            app: Mail.
            timeout_s: The longest `run_loaded` waits for a loading inbox, in seconds.
            poll_s: The seconds between two tries of a loading inbox.
            clock: Returns the monotonic time in seconds.
        """
        self._app = app
        self._timeout_s = timeout_s
        self._poll_s = poll_s
        self._clock = clock
        self._lock = asyncio.Lock()

    def visit(self) -> AbstractAsyncContextManager[None]:
        """As `ScriptedApp.visit`."""
        return self._app.visit()

    async def start(self):
        """As `ScriptedApp.start`."""
        await self._app.start()

    async def run(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Runs one script with `args` as its argv and returns its output.

        `timeout_s` limits the script in seconds, counted from its start.
        """
        async with self._lock:
            return await self._app.run(script, *args, jxa=True, timeout_s=timeout_s)

    async def run_loaded(self, script: str, *args: str) -> str:
        """Runs one read-only script, again every `poll_s` seconds while Mail loads its inbox.

        Scripts that create or change Mail state run through `run`, once per call.
        """
        end = self._clock() + self._timeout_s
        while True:
            try:
                return await self.run(
                    script, *args, timeout_s=max(end - self._clock(), self._poll_s)
                )
            except OsaError as error:
                if not any(code in str(error) for code in LOADING) or self._clock() >= end:
                    raise
                logger.debug("Mail is loading its inbox; reading again")
            await asyncio.sleep(self._poll_s)

    async def ask(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """`run` inside one `visit`."""
        async with self.visit():
            return await self.run(script, *args, timeout_s=timeout_s)

    async def ask_loaded(self, script: str, *args: str) -> str:
        """`run_loaded` inside one `visit`."""
        async with self.visit():
            return await self.run_loaded(script, *args)
