import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.mac.app_launcher import POLL_S
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.iwork_app import TIMEOUT_S, IWorkApp

FIND = """function find(app,p){const ds=app.documents();for(let i=0;i<ds.length;i++){
let f=null;try{f=ds[i].file()}catch(e){}
if(f&&f.toString().normalize("NFC")===p.normalize("NFC"))return ds[i]}return null}
function doc(app,p){const d=find(app,p);
if(!d)throw new Error("JARVIS:"+p+" is closed; iwork_read opens it.");return d}
"""

LIST = """function run(a){const app=Application(a[0]);const out=[];const ds=app.documents();
for(let i=0;i<ds.length;i++){let f="";try{f=ds[i].file()?ds[i].file().toString():""}catch(e){}
out.push({name:ds[i].name(),path:f,modified:ds[i].modified()})}return JSON.stringify(out)}"""

OPEN = (
    FIND
    + """function run(a){const app=Application(a[0]);if(find(app,a[1]))return "open";
app.open(Path(a[1]));
if(!find(app,a[1]))throw new Error("JARVIS:"+a[1]+" stays closed after the open.");
return "opened"}"""
)

ID = FIND + """function run(a){return doc(Application(a[0]),a[1]).id()}"""

MAKE = """function run(a){const app=Application(a[0]);const props={};if(a[1]){
const t=app[a[2]].byName(a[1]);if(!t.exists())throw new Error("JARVIS:No template named "+a[1]+
"; the app's template names: "+app[a[2]].name().join(", ")+".");props[a[3]]=t}
return app.Document(props).make().id()}"""

STATE = """function run(a){const d=Application(a[0]).documents.byId(a[1]);
if(!d.exists())return "gone";
return String(d.modified())+"\\t"+(d.file()?d.file().toString().normalize("NFC"):"")}"""

SEND = """function run(a){const app=Application(a[0]);const d=app.documents.byId(a[1]);
if(a[2]==="save")app.save(d);else if(a[2]==="save_in")app.save(d,{in:Path(a[3])});
else app.close(d,{saving:"yes"});return "sent"}"""
SEND_WAIT_S = 2.0

EXPORT = (
    FIND
    + """function run(a){const app=Application(a[0]);const o=JSON.parse(a[4]);
const special={pdf_image_quality:"PDFImageQuality",raw_kpf:"rawKPF"};const p={};
for(const k in o)p[special[k]||k.replace(/_(\\w)/g,(m,c)=>c.toUpperCase())]=o[k];
const args={to:Path(a[2]),as:a[3]};if(Object.keys(p).length)args.withProperties=p;
app.export(doc(app,a[1]),args);return "exported"}"""
)

CLOSE = (
    FIND
    + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);
if(a[2]==="unmodified"&&d.modified())throw new Error("JARVIS:"+a[1]+
" holds unsaved changes and stays open.");app.close(d,{saving:"no"});return "closed"}"""
)

DISCARD = (
    FIND
    + """function run(a){const app=Application(a[0]);const d=find(app,a[1]);
if(d)app.close(d,{saving:"no"});return "closed"}"""
)

PASSWORD = (
    FIND
    + """function run(a){const app=Application(a[0]);const d=doc(app,a[1]);
if(a[2]==="set")app.setPassword(a[3],{to:d,hint:a[4],savingInKeychain:false});
else app.removePassword(a[3],{from:d});return String(d.passwordProtected())}"""
)

TEMPLATES = {
    ".pages": ("templates", "documentTemplate"),
    ".key": ("themes", "documentTheme"),
    ".numbers": ("templates", "documentTemplate"),
}


class IWorkDocuments:
    """The documents of Pages, Keynote and Numbers, each addressed by its file path.

    `apps` maps a file suffix (`.pages`, `.key`, `.numbers`) to its `IWorkApp`. `open` finds the
    open document whose file is the path or opens the file, giving the front back through
    `keeper`; `create` makes a document from a template or theme and saves it at the path at
    once. `save`, `export` and `close` act on an open document. A save, and a close that saves,
    goes to the app as a JXA call that waits `SEND_WAIT_S` seconds for the app's reply, which the
    apps leave out, and the document's state is read every `poll_s` seconds until it shows the
    save, for up to `timeout_s` seconds. The
    instance remembers the paths it opened or created; `opened(path)` answers whether it holds
    the path. `password` sets or removes a document's password and saves it. `trash` closes
    the document without saving when its app runs and moves the file to the Trash through
    `foundation`'s `NSFileManager`.
    """

    def __init__(
        self,
        apps: dict[str, IWorkApp],
        keeper: FocusKeeper,
        foundation: Any,
        poll_s: float = POLL_S,
        timeout_s: float = TIMEOUT_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._apps = apps
        self._keeper = keeper
        self._foundation = foundation
        self._poll_s = poll_s
        self._timeout_s = timeout_s
        self._clock = clock
        self._opened: set[str] = set()

    def app(self, path: str) -> IWorkApp:
        """Returns the app of `path` by its suffix, raising `ValueError` for any other file."""
        suffix = Path(path).suffix.lower()
        if suffix not in self._apps:
            raise ValueError(
                f"{path} is no Pages, Keynote or Numbers document; the tools take .pages, .key "
                "and .numbers files."
            )
        return self._apps[suffix]

    def opened(self, path: str) -> bool:
        """Returns whether this instance opened or created the document at `path`."""
        return path in self._opened

    async def documents(self) -> list[dict[str, Any]]:
        """Returns the open documents of the running apps: app, name, path and modified."""
        found = []
        for app in self._apps.values():
            if not await app.running():
                continue
            for item in json.loads(await app.ask(LIST)):
                found.append({"app": app.name, **item})
        return found

    async def open(self, path: str):
        """Opens the document at `path` unless an open document has that file."""
        app = self.app(path)
        before = await self._keeper.front()
        if await app.ask(OPEN, path) == "opened":
            self._opened.add(path)
        await self._keeper.restore(before, app.bundle)

    async def create(self, path: str, template: str) -> str:
        """Makes a document from `template` (empty for the default), saves it at `path`.

        Returns the document's name.
        """
        app = self.app(path)
        collection, key = TEMPLATES[Path(path).suffix.lower()]
        before = await self._keeper.front()
        document_id = await app.ask(MAKE, template, collection, key)
        await self._keeper.restore(before, app.bundle)
        await self._send(app, document_id, "save_in", path)
        await self._settle(app, document_id, f"false\t{path}", f"the save of {path}")
        self._opened.add(path)
        return Path(path).name

    async def save(self, path: str, save_as: str):
        """Saves the open document at `path` in place, or at `save_as` when it is given."""
        app = self.app(path)
        document_id = await app.ask(ID, path)
        target = save_as or path
        await self._send(app, document_id, "save_in" if save_as else "save", target)
        await self._settle(app, document_id, f"false\t{target}", f"the save of {target}")
        if save_as and path in self._opened:
            self._opened.discard(path)
            self._opened.add(save_as)

    async def export(self, path: str, to: str, format: str, options: dict[str, Any]):
        """Exports the open document at `path` to the file `to` in `format` with `options`."""
        await self.app(path).ask(EXPORT, path, to, format, json.dumps(options))

    async def close(self, path: str, saving: str):
        """Closes the open document at `path`.

        `saving` is `yes`, `no`, or `unmodified`, which closes a document without changes and
        answers a changed one with a `ValueError`.
        """
        app = self.app(path)
        if saving == "yes":
            document_id = await app.ask(ID, path)
            await self._send(app, document_id, "close", "")
            await self._settle(app, document_id, "gone", f"the close of {path}")
        else:
            await app.ask(CLOSE, path, saving)
        self._opened.discard(path)

    async def password(self, path: str, password: str, hint: str, remove: bool) -> str:
        """Sets `password` with `hint` on the document at `path`, or removes it, and saves.

        Returns a line naming the change.
        """
        await self.app(path).ask(PASSWORD, path, "remove" if remove else "set", password, hint)
        await self.save(path, "")
        return f"{'Removed the password from' if remove else 'Set the password on'} {path}."

    async def trash(self, path: str) -> str:
        """Closes the document at `path` without saving and moves its file to the Trash."""
        app = self.app(path)
        if await app.running():
            await app.ask(DISCARD, path)
        self._opened.discard(path)
        await asyncio.to_thread(self._move, path)
        return f"Moved {path} to the Trash."

    async def _send(self, app: IWorkApp, document_id: str, mode: str, target: str):
        try:
            await app.ask(SEND, document_id, mode, target, timeout_s=SEND_WAIT_S)
        except TimeoutError:
            logger.debug("{} took the {} of {} without a reply", app.name, mode, document_id)

    async def _settle(self, app: IWorkApp, document_id: str, state: str, what: str):
        end = self._clock() + self._timeout_s
        while await app.ask(STATE, document_id) != state:
            if self._clock() >= end:
                raise TimeoutError(
                    f"{app.name} holds {what} unconfirmed after {self._timeout_s:.0f} s; "
                    "iwork_documents shows whether it landed."
                )
            await asyncio.sleep(self._poll_s)

    def _move(self, path: str):
        url = self._foundation.NSURL.fileURLWithPath_(path)
        manager = self._foundation.NSFileManager.defaultManager()
        moved, _, error = manager.trashItemAtURL_resultingItemURL_error_(url, None, None)
        if not moved:
            raise RuntimeError(f"{path} stays in place: {error.localizedDescription()}")
