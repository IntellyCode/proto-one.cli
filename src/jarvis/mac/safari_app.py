import json

from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner
from jarvis.mac.safari_tab import SafariTab

BUNDLE = "com.apple.Safari"
CLOSED = "CLOSED"
HEAD = 'function run(a){const s=Application("com.apple.Safari");if(!s.running())return "CLOSED";'
WHERE = """function where(s,a){if(a[0]===""){const w=s.windows[0];
if(!w.exists())throw new Error("Safari has no window open.");return [w,w.currentTab];}
const w=s.windows.byId(parseInt(a[0]));
if(!w.exists())throw new Error("Safari has no window "+a[0]+"; safari_tabs lists its tabs.");
const t=w.tabs[parseInt(a[1])-1];
if(!t.exists())throw new Error("Safari window "+a[0]+" has no tab "+a[1]+
"; safari_tabs lists its tabs.");
return [w,t];}
function info(w,t){return {window:w.id(),tab:t.index(),title:t.name()||"",url:t.url()||"",
current:w.currentTab.index()===t.index()};}
"""
TABS = HEAD + """const out=[];for(const w of s.windows()){let names;
try{names=w.tabs.name();}catch(e){continue;}
const urls=w.tabs.url();const id=w.id();const cur=w.currentTab.index();
for(let i=0;i<names.length;i++){out.push({window:id,tab:i+1,title:names[i]||"",url:urls[i]||"",
current:cur===i+1});}}return JSON.stringify(out)}"""
TAB = WHERE + HEAD + "const [w,t]=where(s,a);return JSON.stringify(info(w,t))}"
TEXT = WHERE + HEAD + """const [w,t]=where(s,a);const r=info(w,t);r.text=t.text()||"";
return JSON.stringify(r)}"""
PAGE = WHERE + HEAD + """const [w,t]=where(s,a);const r=s.doJavaScript(a[2],{in:t});
return (r===undefined||r===null)?"":String(r)}"""
NAVIGATE = WHERE + HEAD + "const [w,t]=where(s,a);t.url=a[2];return JSON.stringify(info(w,t))}"
CLOSE = WHERE + HEAD + 'const [w,t]=where(s,a);t.close();return "ok"}'
OPEN = HEAD + """let w=null;if(a[1]!==""){const m=s.windows.byId(parseInt(a[1]));if(m.exists())w=m;}
if(w===null){s.documents.push(s.Document({url:a[0]}));w=s.windows[0];
return JSON.stringify({window:w.id(),tab:w.currentTab.index(),url:a[0]});}
w.tabs.push(s.Tab({url:a[0]}));return JSON.stringify({window:w.id(),tab:w.tabs.length,url:a[0]})}"""


class SafariApp:
    """Reads Safari's tabs and pages and opens, navigates and closes tabs through JXA.

    A tab is named `window:tab`, the window's id and the tab's index; the empty name is the tab
    the front window shows. Each call runs one fixed script of this module through `OsaRunner`,
    with tab names, URLs and page code as argv. `open(url)` starts a closed Safari hidden and
    opens `url` as a new tab of Jarvis's own window, which it makes when none is open, and
    gives the front back to the app that held it. `owns(tab)` holds for the tabs of the windows
    Jarvis made. Reads of a closed Safari raise `AccessError`, as does Automation turned off.
    """

    def __init__(self, runner: OsaRunner, launcher: AppLauncher, keeper: FocusKeeper):
        self._runner = runner
        self._launcher = launcher
        self._keeper = keeper
        self._window = ""
        self._windows: set[int] = set()

    async def tabs(self) -> list[SafariTab]:
        """Returns every tab of every Safari window."""
        return [SafariTab(**item) for item in json.loads(await self._ask(TABS))]

    async def tab(self, ref: str) -> SafariTab:
        """Returns the tab named `ref`."""
        return SafariTab(**json.loads(await self._ask(TAB, *_where(ref))))

    async def text(self, ref: str) -> tuple[SafariTab, str]:
        """Returns the tab named `ref` and its page's rendered text."""
        item = json.loads(await self._ask(TEXT, *_where(ref)))
        return SafariTab(**{key: item[key] for key in item if key != "text"}), item["text"]

    async def page(self, ref: str, code: str) -> str:
        """Runs `code` in the page of the tab named `ref` and returns its value as text."""
        return await self._ask(PAGE, *_where(ref), code)

    async def navigate(self, ref: str, url: str) -> SafariTab:
        """Loads `url` in the tab named `ref` and returns the tab."""
        return SafariTab(**json.loads(await self._ask(NAVIGATE, *_where(ref), url)))

    async def close(self, ref: str):
        """Closes the tab named `ref`."""
        await self._ask(CLOSE, *_where(ref))

    async def open(self, url: str) -> SafariTab:
        """Opens `url` in a new tab of Jarvis's own window, in the background."""
        before = await self._keeper.front()
        try:
            if not await self._launcher.ensure(BUNDLE):
                raise AccessError(
                    "Safari is still starting; the request can run again in a moment."
                )
            tab = SafariTab(**json.loads(await self._ask(OPEN, url, self._window)))
        finally:
            await self._keeper.restore(before, BUNDLE)
        self._window = str(tab.window)
        self._windows.add(tab.window)
        return tab

    def owns(self, tab: SafariTab) -> bool:
        """Returns whether `tab` lives in a window Jarvis made."""
        return tab.window in self._windows

    async def _ask(self, script: str, *args: str) -> str:
        try:
            answer = await self._runner.jxa(script, *args)
        except OsaError as error:
            if "-1743" in str(error):
                raise AccessError(
                    "Automation of Safari for Terminal is off; the owner turns it on in "
                    "System Settings, Privacy & Security, Automation."
                ) from error
            raise
        if answer == CLOSED:
            raise AccessError("Safari is closed; safari_open opens a page in it.")
        return answer


def _where(ref: str) -> tuple[str, str]:
    """Returns the window id and tab index of `ref` as argv, two empty strings for the front tab."""
    if not ref:
        return "", ""
    window, _, index = ref.partition(":")
    if not (window.isdigit() and index.isdigit()):
        raise ValueError(
            f"A Safari tab is named window:tab, for example 4821:2; '{ref}' names none."
        )
    return window, index
