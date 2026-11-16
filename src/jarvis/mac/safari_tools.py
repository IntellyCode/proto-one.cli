"""The Safari tools of a worker: tabs, pages, bookmarks and the staged page actions."""

import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.mac.safari_app import SafariApp
from jarvis.mac.safari_bookmarks import SafariBookmarks
from jarvis.mac.safari_page import SafariPage
from jarvis.mac.tool_reply import guarded, text

READ_ONLY = ToolAnnotations(readOnlyHint=True)
TAB_CAP = 200
RESULT_CAP = 20000
CONTROLS = (
    "a,button,input,select,textarea,summary,[role=button],[role=link],[role=menuitem],"
    "[role=tab],[onclick]"
)
FIELDS = "input:not([type=hidden]),textarea,select"
FORMS = "form,button[type=submit],input[type=submit],input[type=image]"
WEIGHTY = re.compile(
    r"\b(pay|buy|order|checkout|check out|purchase|post|send|publish|delete|confirm|submit)",
    re.IGNORECASE,
)
STAGED = (
    "Staged as {id}. The gate reads this back to {owner} in its turn, one staged action at a "
    "time: «{readback}». Finish the parts of the task that stand without his answer, then end "
    "your turn and name the open action in `detail`. A message follows with `{id} done: ...`, "
    "`{id} failed: ...`, `{id} dropped: ...` or `{id} expired: ...`."
)
MISSING = "No element of the page matches; safari_find lists the elements with their n."
WEB = ("http", "https")
PAGE_SCHEMES = ("", "http", "https", "javascript")
WEB_ONLY = "Safari opens http and https addresses only."

TAB = {
    "type": "string",
    "description": (
        "The tab as window:tab, as safari_tabs lists it, for example 4821:2. Left out, the tab "
        "Safari's front window shows."
    ),
}
SELECTOR = {"type": "string", "description": "A CSS selector the element matches."}
TEXT = {
    "type": "string",
    "description": "Words the element's visible text, value, label or placeholder holds.",
}
N = {
    "type": "integer",
    "minimum": 0,
    "default": 0,
    "description": "Which of the matching elements, counted from 0, as safari_find numbers them.",
}
LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 50,
    "description": "How many to list, at most 200; 50 by default.",
}

TABS = (
    "safari_tabs",
    "Lists every tab of every Safari window: its window:tab name, title and URL, and which tab "
    "each window shows.",
    {"type": "object", "properties": {}},
    READ_ONLY,
)

READ = (
    "safari_read",
    "Returns the title, the URL and the rendered text of a Safari tab's page.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "max_chars": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100000,
                "default": 20000,
                "description": "The most characters of page text to return; 20000 by default.",
            },
        },
    },
    READ_ONLY,
)

FIND = (
    "safari_find",
    "Lists the elements of a Safari page that match a CSS selector or hold some words, each "
    "with its n, tag, text, link, type, name, id and form. Without a selector it lists links, "
    "buttons, fields and other controls.",
    {
        "type": "object",
        "properties": {"tab": TAB, "selector": SELECTOR, "text": TEXT, "limit": LIMIT},
    },
    READ_ONLY,
)

LINKS = (
    "safari_links",
    "Lists the links of a Safari page with their text and address.",
    {"type": "object", "properties": {"tab": TAB, "limit": LIMIT}},
    READ_ONLY,
)

BOOKMARKS = (
    "safari_bookmarks",
    "Lists the owner's Safari bookmarks and reading list whose folder, title or address holds "
    "the query, each with its folder, title and address.",
    {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Words the bookmark holds; left out, every bookmark.",
            },
            "limit": LIMIT,
        },
    },
    READ_ONLY,
)

OPEN = (
    "safari_open",
    "Opens an address as a new tab of Jarvis's own Safari window, in the background, and "
    "returns the tab's window:tab name. The owner's front app keeps the front.",
    {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The full address, https:// included."}
        },
        "required": ["url"],
    },
)

NAVIGATE = (
    "safari_navigate",
    "Loads an address in a Safari tab.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "url": {"type": "string", "description": "The full address, https:// included."},
        },
        "required": ["tab", "url"],
    },
)

SCROLL = (
    "safari_scroll",
    "Scrolls a Safari page to its top or bottom, to an element, or by a number of pixels, and "
    "returns the scroll position, the page height and the view height.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "to": {
                "type": "string",
                "enum": ["top", "bottom"],
                "description": "An end of the page.",
            },
            "by": {"type": "integer", "description": "Pixels to scroll, positive downward."},
            "selector": SELECTOR,
            "text": TEXT,
            "n": N,
        },
    },
)

CLICK = (
    "safari_click",
    "Clicks an element of a Safari page: a link, a button, a tab or another control. A click "
    "that buys, pays, orders, posts, sends, publishes, deletes, confirms or submits a form "
    "stages for the owner's yes.",
    {
        "type": "object",
        "properties": {"tab": TAB, "selector": SELECTOR, "text": TEXT, "n": N},
    },
)

FILL = (
    "safari_fill",
    "Types a value into a field of a Safari page: a text box, a text area or a menu. The form "
    "stays unsent; safari_submit sends it.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "selector": SELECTOR,
            "text": TEXT,
            "n": N,
            "value": {"type": "string", "description": "The value to put in the field."},
        },
        "required": ["value"],
    },
)

SUBMIT = (
    "safari_submit",
    "Submits a form of a Safari page, picked as the form or its submit button. It stages for "
    "the owner's yes.",
    {
        "type": "object",
        "properties": {"tab": TAB, "selector": SELECTOR, "text": TEXT, "n": N},
    },
)

CLOSE = (
    "safari_close_tab",
    "Closes a Safari tab. Tabs of Jarvis's own window close at once; any other tab stages for "
    "the owner's yes.",
    {"type": "object", "properties": {"tab": TAB}, "required": ["tab"]},
)

SCRIPT = (
    "safari_js",
    "Runs JavaScript in a Safari page and returns the value of its last expression as text. It "
    "stages for the owner's yes; the typed Safari tools serve reading and clicking at once.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "code": {"type": "string", "description": "The JavaScript to run in the page."},
        },
        "required": ["code"],
    },
)


class SafariTools:
    """The Safari tools of a worker.

    `tools()` returns a fresh list of every Safari tool. Reads, opening, navigating, scrolling,
    filling and plain clicks run at once. `stage(readback, run)` takes a submit, a click whose
    element buys, pays, orders, posts, sends, publishes, deletes, confirms or submits a form, a
    click on a link outside http, https and the page's own script, the close of a tab outside
    Jarvis's own window, and any JavaScript, and its id comes back to the worker. Opening and
    navigating take http and https addresses. Page text and JavaScript answers end at their
    character caps, the tab list at `TAB_CAP` tabs.
    """

    def __init__(
        self,
        app: SafariApp,
        page: SafariPage,
        bookmarks: SafariBookmarks,
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        owner_label: str,
    ):
        self._app = app
        self._page = page
        self._bookmarks = bookmarks
        self._stage = stage
        self._owner = owner_label

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the Safari tools."""
        return [
            tool(*TABS)(guarded(self._tabs)),
            tool(*READ)(guarded(self._read)),
            tool(*FIND)(guarded(self._find)),
            tool(*LINKS)(guarded(self._links)),
            tool(*BOOKMARKS)(guarded(self._bookmarks_search)),
            tool(*OPEN)(guarded(self._open)),
            tool(*NAVIGATE)(guarded(self._navigate)),
            tool(*SCROLL)(guarded(self._scroll)),
            tool(*CLICK)(guarded(self._click)),
            tool(*FILL)(guarded(self._fill)),
            tool(*SUBMIT)(guarded(self._submit)),
            tool(*CLOSE)(guarded(self._close)),
            tool(*SCRIPT)(guarded(self._script)),
        ]

    async def _tabs(self, args: dict[str, Any]) -> dict[str, Any]:
        tabs = await self._app.tabs()
        if not tabs:
            return text("Safari has no tab open.")
        lines = [
            f"{tab.ref}{' (shown)' if tab.current else ''} {tab.title}: {tab.url}"
            for tab in tabs[:TAB_CAP]
        ]
        if len(tabs) > TAB_CAP:
            lines.append(f"{len(tabs) - TAB_CAP} more tabs follow.")
        return text("\n".join(lines))

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        tab, page = await self._app.text(args.get("tab", ""))
        cap = args.get("max_chars", 20000)
        tail = f"\n[{len(page) - cap} more characters]" if len(page) > cap else ""
        return text(f"{tab.ref} {tab.title}: {tab.url}\n\n{page[:cap]}{tail}")

    async def _find(self, args: dict[str, Any]) -> dict[str, Any]:
        found = await self._page.find(
            args.get("tab", ""),
            args.get("selector") or CONTROLS,
            args.get("text", ""),
            args.get("limit", 50),
        )
        lines = [f"{found['count']} elements match on {found['host']}."]
        lines += [_element(item) for item in found["items"]]
        return text("\n".join(lines))

    async def _links(self, args: dict[str, Any]) -> dict[str, Any]:
        found = await self._page.links(args.get("tab", ""), args.get("limit", 50))
        lines = [f"{found['count']} links on {found['host']}."]
        lines += [f"{item['text']}: {item['href']}" for item in found["items"]]
        return text("\n".join(lines))

    async def _bookmarks_search(self, args: dict[str, Any]) -> dict[str, Any]:
        found = self._bookmarks.search(args.get("query", ""), args.get("limit", 50))
        if not found:
            return text("Safari holds no bookmark that matches.")
        return text("\n".join(f"{folder} | {title}: {url}" for folder, title, url in found))

    async def _open(self, args: dict[str, Any]) -> dict[str, Any]:
        if urlsplit(args["url"]).scheme.lower() not in WEB:
            return text(WEB_ONLY)
        tab = await self._app.open(args["url"])
        return text(f"Opened {tab.url} as tab {tab.ref} of Jarvis's own Safari window.")

    async def _navigate(self, args: dict[str, Any]) -> dict[str, Any]:
        if urlsplit(args["url"]).scheme.lower() not in WEB:
            return text(WEB_ONLY)
        tab = await self._app.navigate(args["tab"], args["url"])
        return text(f"Tab {tab.ref} is loading {args['url']}.")

    async def _scroll(self, args: dict[str, Any]) -> dict[str, Any]:
        words = args.get("text", "")
        place = await self._page.scroll(
            args.get("tab", ""),
            args.get("to", ""),
            args.get("by", 0),
            args.get("selector") or (CONTROLS if words else ""),
            words,
            args.get("n", 0),
        )
        if place is None:
            return text(MISSING)
        return text(
            f"Scrolled to {place['y']} of {place['height']} pixels; the view shows "
            f"{place['view']}."
        )

    async def _click(self, args: dict[str, Any]) -> dict[str, Any]:
        ref, selector, words, n = _target(args, CONTROLS)
        element = await self._page.describe(ref, selector, words, n)
        if element is None:
            return text(MISSING)
        if _weighty(element):
            ref = ref or (await self._app.tab("")).ref
            return self._staged(
                f"click «{element['text']}» on {element['host']}",
                lambda: self._click_now(ref, selector, words, n),
            )
        return text(await self._click_now(ref, selector, words, n))

    async def _click_now(self, ref: str, selector: str, words: str, n: int) -> str:
        element = await self._page.click(ref, selector, words, n)
        if element is None:
            return MISSING
        return f"Clicked {_element(element)}"

    async def _fill(self, args: dict[str, Any]) -> dict[str, Any]:
        ref, selector, words, n = _target(args, FIELDS)
        element = await self._page.fill(ref, selector, words, n, args["value"])
        if element is None:
            return text(MISSING)
        return text(f"Filled {_element(element)}")

    async def _submit(self, args: dict[str, Any]) -> dict[str, Any]:
        ref, selector, words, n = _target(args, FORMS)
        element = await self._page.describe(ref, selector, words, n)
        if element is None:
            return text(MISSING)
        ref = ref or (await self._app.tab("")).ref
        fields = ", ".join(element["fields"]) or "no filled fields"
        readback = (
            f"submit the form on {element['host']} to {element['action'] or 'the same page'}, "
            f"with {fields}"
        )
        return self._staged(readback, lambda: self._submit_now(ref, selector, words, n))

    async def _submit_now(self, ref: str, selector: str, words: str, n: int) -> str:
        element = await self._page.submit(ref, selector, words, n)
        if element is None:
            return MISSING
        return f"Submitted the form on {element['host']}."

    async def _close(self, args: dict[str, Any]) -> dict[str, Any]:
        tab = await self._app.tab(args["tab"])
        if self._app.owns(tab):
            return text(await self._close_now(tab.ref))
        return self._staged(
            f"close the Safari tab «{tab.title}» ({tab.url})", lambda: self._close_now(tab.ref)
        )

    async def _close_now(self, ref: str) -> str:
        await self._app.close(ref)
        return f"Closed tab {ref}."

    async def _script(self, args: dict[str, Any]) -> dict[str, Any]:
        tab = await self._app.tab(args.get("tab", ""))
        code = args["code"]
        return self._staged(
            f"run JavaScript in the Safari tab «{tab.title}» on {urlsplit(tab.url).netloc}: "
            f"{code}",
            lambda: self._script_now(tab.ref, code),
        )

    async def _script_now(self, ref: str, code: str) -> str:
        answer = await self._app.page(ref, code)
        if len(answer) > RESULT_CAP:
            return f"{answer[:RESULT_CAP]}\n[{len(answer) - RESULT_CAP} more characters]"
        return answer or "The script ran; its value is empty."

    def _staged(self, readback: str, run: Callable[[], Awaitable[str]]) -> dict[str, Any]:
        action_id = self._stage(readback, run)
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))


def _target(args: dict[str, Any], selector: str) -> tuple[str, str, str, int]:
    """Returns the tab, selector, words and n of a page tool's arguments."""
    return (
        args.get("tab", ""),
        args.get("selector") or selector,
        args.get("text", ""),
        args.get("n", 0),
    )


def _weighty(element: dict[str, Any]) -> bool:
    """Returns whether a click on `element` stages.

    A submit, a POST form, a weighty word and a link outside http, https and the page's own
    script stage.
    """
    control = element["tag"] in ("a", "button") or element["type"] in ("submit", "button", "image")
    words = " ".join((element["text"], element["name"], element["id"]))
    return (
        element["submit"]
        or urlsplit(element["href"]).scheme.lower() not in PAGE_SCHEMES
        or (control and element["method"] == "post")
        or WEIGHTY.search(words) is not None
    )


def _element(item: dict[str, Any]) -> str:
    """Returns one described element as a line."""
    parts = [f"n={item['n']}", item["tag"]]
    if item["type"]:
        parts.append(f"type={item['type']}")
    if item["name"]:
        parts.append(f"name={item['name']}")
    if item["id"]:
        parts.append(f"id={item['id']}")
    if item["method"]:
        parts.append(f"form={item['method'].upper()} {item['action']}")
    line = " ".join(parts) + f": {item['text']}"
    return f"{line} -> {item['href']}" if item["href"] else line
