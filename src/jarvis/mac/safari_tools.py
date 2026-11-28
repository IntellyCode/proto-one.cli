"""The Safari tools of System 1: tabs, pages, bookmarks and the page actions."""

import asyncio
import mimetypes
import os
import unicodedata
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.safari_app import SafariApp
from jarvis.mac.safari_bookmarks import SafariBookmarks
from jarvis.mac.safari_page import SafariPage
from jarvis.mac.send_approval import CONFIRM, MARK, SendApproval
from jarvis.mac.tool_reply import LIMIT, guarded
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text

TAB_CAP = 200
RESULT_CAP = 20000
CONTROLS = (
    "a,button,input,select,textarea,summary,[role=button],[role=link],[role=menuitem],"
    "[role=tab],[onclick]"
)
FIELDS = (
    "input:not([type=hidden]),textarea,select,"
    "[contenteditable]:not([contenteditable=false]),[role=textbox]"
)
FORMS = "form,button[type=submit],input[type=submit],input[type=image]"
MISSING = "No element of the page matches; safari_find lists the elements with their n."
WEB = ("http", "https")
FILES = (".html", ".htm", ".pdf")
UPLOAD_CAP = 20_000_000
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
WAIT = {
    "type": "number",
    "minimum": 0,
    "maximum": 30,
    "description": "Seconds to wait for the page to finish loading before the answer comes back.",
}
N = {
    "type": "integer",
    "minimum": 0,
    "default": 0,
    "description": "Which of the matching elements, counted from 0, as safari_find numbers them.",
}

TABS = (
    "safari_tabs",
    "Lists every tab of every Safari window.\n"
    "\n"
    "- Each line holds the window:tab name, the title and the URL.\n"
    "- The tab each window shows is marked.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

READ = (
    "safari_read",
    "Returns the title, the URL and the rendered text of a Safari tab's page.\n"
    "\n"
    "- `source` returns the HTML source in place of the rendered text.\n"
    "- `save_to` writes the HTML source to a new .html file inside the write folders.",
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
            "source": {
                "type": "boolean",
                "description": "True returns the page's HTML source in place of its text.",
            },
            "save_to": {
                "type": "string",
                "description": "The absolute path of a new .html file that receives the source.",
            },
        },
    },
)

FIND = (
    "safari_find",
    "Lists the elements of a Safari page that match a CSS selector or hold some words.\n"
    "\n"
    "- Each line holds the element's n, tag, text, link, type, name, id and form.\n"
    "- A call with no selector lists links, buttons, fields and other controls.",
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
    "the query.\n"
    "\n"
    "- Each line holds the folder, title and address.",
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
    "Opens a page in a new background tab of Jarvis's own Safari window and returns the tab's "
    "window:tab name.\n"
    "\n"
    "- The owner's front app keeps the front.\n"
    "- `url` opens an address, `search` runs the owner's search engine on some words, `path` "
    "opens a local .html, .htm or .pdf file inside the readable folders.\n"
    "- `to: reading_list` adds `url` to the owner's reading list.\n"
    "- `to: mail` opens a new Mail message holding the contents of `tab`; the owner sends it.",
    {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The full address, https:// included."},
            "search": {"type": "string", "description": "The words to search the web for."},
            "path": {"type": "string", "description": "The absolute path of a local file."},
            "to": {
                "type": "string",
                "enum": ["tab", "reading_list", "mail"],
                "default": "tab",
                "description": "Where the page goes; a new tab by default.",
            },
            "title": {"type": "string", "description": "The reading list item's title."},
            "preview": {"type": "string", "description": "The reading list item's preview text."},
            "tab": TAB,
            "wait": WAIT,
        },
    },
)

NAVIGATE = (
    "safari_navigate",
    "Loads an address in a Safari tab, shows the tab, or moves it to another window.\n"
    "\n"
    "- `show` makes the tab the one its window shows.\n"
    "- `to_window` moves the tab to the end of another Safari window.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "url": {"type": "string", "description": "The full address, https:// included."},
            "show": {
                "type": "boolean",
                "description": "True makes the tab the one its window shows.",
            },
            "to_window": {
                "type": "integer",
                "description": "The id of the window that receives the tab, as safari_tabs "
                "lists the windows.",
            },
            "wait": WAIT,
        },
        "required": ["tab"],
    },
)

SCROLL = (
    "safari_scroll",
    "Scrolls a Safari page to its top or bottom, to an element, or by a number of pixels.\n"
    "\n"
    "- The scrolled area is the element's scrolling container, or the page's main one.\n"
    "- The result holds the pixels moved, the scroll position, the scrolled area's height, "
    "the view height and how many links the area holds and newly loaded.",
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
    "Clicks an element of a Safari page: a link, a button, a tab or another control.\n"
    "\n"
    "- A click on a form's submit button is a submit and follows the two steps of "
    "`safari_submit`: the first call, without `confirm`, returns the preview and a code; a "
    "second call with `confirm` set to the code submits.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "selector": SELECTOR,
            "text": TEXT,
            "n": N,
            "confirm": CONFIRM,
        },
    },
)

FILL = (
    "safari_fill",
    "Types a value into a field of a Safari page: a text box, a text area, a rich-text "
    "message box or a menu.\n"
    "\n"
    "- The value replaces the field's contents.\n"
    "- The form stays unsent until `safari_submit` sends it.",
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
    "Submits a form of a Safari page, picked as the form or its submit button.\n"
    "\n"
    "- The first call, without `confirm`, returns the form with its fields and a one-time "
    "code.\n"
    "- A second call with the same arguments and `confirm` set to the code submits.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "selector": SELECTOR,
            "text": TEXT,
            "n": N,
            "confirm": CONFIRM,
        },
    },
)

UPLOAD = (
    "safari_upload",
    "Gives a Safari page a local file through its file input.\n"
    "\n"
    "- A drop zone takes the file by a drop when the element picked is a drop zone.\n"
    "- The input is read back to confirm the file arrived.\n"
    "- The page receives the file as if the owner had chosen it; the form stays unsent until "
    "`safari_submit` sends it.\n"
    "- It works with Safari in the background.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "path": {"type": "string", "description": "The absolute path of the file."},
            "selector": {
                "type": "string",
                "description": "A CSS selector for the file input or the drop zone; "
                "`input[type=file]` by default.",
            },
            "text": TEXT,
            "n": N,
        },
        "required": ["path"],
    },
)

CLOSE = (
    "safari_close_tab",
    "Closes a Safari tab.\n"
    "\n"
    "- `window` closes the whole window that holds the tab.",
    {
        "type": "object",
        "properties": {
            "tab": TAB,
            "window": {
                "type": "boolean",
                "description": "True closes the tab's whole window.",
            },
        },
        "required": ["tab"],
    },
)

SCRIPT = (
    "safari_js",
    "Runs JavaScript in a Safari page and returns the value of its last expression as text.",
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
    """The Safari tools of System 1.

    `tools()` returns a fresh list of every Safari tool. Every tool runs at once except a
    submit: a form's submit and a click on a submit control go through `approval`, whose preview
    names the site, the form's target and its filled fields. Opening and
    navigating take http and https addresses; a local file opens once `readable` returns None
    for its path, and `save_to` writes a new file once `writable` returns None for its path,
    the read and write rules of the file tools; any other answer is the tool's reply.
    `safari_upload` reads a file once `readable` returns None for its path.
    Page text, page source and JavaScript answers end at their character caps, the tab list at
    `TAB_CAP` tabs.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = (
        "Safari: your own window with tabs, page text, links, find, bookmarks, clicks, "
        "forms, uploads and scripts."
    )
    JUDGED: frozenset[str] = frozenset({"safari_js", "safari_click", "safari_submit"})

    def __init__(
        self,
        app: SafariApp,
        page: SafariPage,
        bookmarks: SafariBookmarks,
        approval: SendApproval,
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
    ):
        self._app = app
        self._page = page
        self._bookmarks = bookmarks
        self._approval = approval
        self._readable = readable
        self._writable = writable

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
            tool(*CLICK, annotations=MARK)(guarded(self._click)),
            tool(*FILL)(guarded(self._fill)),
            tool(*SUBMIT, annotations=MARK)(guarded(self._submit)),
            tool(*UPLOAD)(guarded(self._upload)),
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
        ref = args.get("tab", "")
        if args.get("save_to"):
            return await self._save(ref, args["save_to"])
        tab, page = await (self._app.source if args.get("source") else self._app.text)(ref)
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

    async def _save(self, ref: str, save_to: str) -> dict[str, Any]:
        path = _absolute(save_to)
        if Path(path).suffix.lower() != ".html":
            return text(f"{path} takes the ending .html.")
        reason = await self._writable(path)
        if reason is None and os.path.exists(path):
            reason = f"{path} already exists; pick a free name."
        if reason is not None:
            return text(reason)
        tab, page = await self._app.source(ref)
        Path(path).write_text(page, encoding="utf-8")
        return text(f"Saved the source of tab {tab.ref} ({len(page)} characters) to {path}.")

    async def _open(self, args: dict[str, Any]) -> dict[str, Any]:
        destination = args.get("to", "tab")
        if destination == "mail":
            return await self._mail(args.get("tab", ""))
        if destination == "reading_list":
            return await self._reading_list(args)
        if args.get("search"):
            tab = await self._app.search(args["search"])
            return text(
                f"Searching the web for {args['search']} in tab {tab.ref} of Jarvis's own "
                f"Safari window.{await self._loaded(tab.ref, args)}"
            )
        if args.get("path"):
            return await self._open_file(args)
        if not args.get("url"):
            return text("safari_open takes a url, a search or a path.")
        if urlsplit(args["url"]).scheme.lower() not in WEB:
            return text(WEB_ONLY)
        tab = await self._app.open(args["url"])
        return text(
            f"Opened {tab.url} as tab {tab.ref} of Jarvis's own Safari window."
            f"{await self._loaded(tab.ref, args)}"
        )

    async def _open_file(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _absolute(args["path"])
        if Path(path).suffix.lower() not in FILES:
            return text(f"Safari opens local files that end in {', '.join(FILES)}.")
        reason = await self._readable(path)
        if reason is not None:
            return text(reason)
        tab = await self._app.open(Path(path).as_uri())
        return text(
            f"Opened {path} as tab {tab.ref} of Jarvis's own Safari window."
            f"{await self._loaded(tab.ref, args)}"
        )

    async def _reading_list(self, args: dict[str, Any]) -> dict[str, Any]:
        if urlsplit(args.get("url", "")).scheme.lower() not in WEB:
            return text(WEB_ONLY)
        await self._app.add_reading_list_item(
            args["url"], args.get("title", ""), args.get("preview", "")
        )
        return text(f"Added {args['url']} to the owner's reading list.")

    async def _mail(self, ref: str) -> dict[str, Any]:
        tab = await self._app.tab(ref)
        await self._app.email(tab.ref)
        return text(
            f"Mail holds a new message with the contents of tab {tab.ref}; the owner sends it."
        )

    async def _loaded(self, ref: str, args: dict[str, Any]) -> str:
        """Returns the load report after `args['wait']` seconds, empty when no wait is asked."""
        if not args.get("wait"):
            return ""
        done = await self._page.wait(ref, args["wait"])
        return " The page finished loading." if done else " The page is still loading."

    async def _navigate(self, args: dict[str, Any]) -> dict[str, Any]:
        ref = args["tab"]
        notes = []
        if args.get("url"):
            if urlsplit(args["url"]).scheme.lower() not in WEB:
                return text(WEB_ONLY)
            tab = await self._app.navigate(ref, args["url"])
            notes.append(f"Tab {tab.ref} is loading {args['url']}.{await self._loaded(ref, args)}")
        if args.get("show"):
            tab = await self._app.show(ref)
            notes.append(f"Tab {tab.ref} is the tab its window shows.")
        if "to_window" in args:
            notes.append(await self._move(ref, args["to_window"]))
        return text(" ".join(notes) or "safari_navigate takes a url, show or to_window.")

    async def _move(self, ref: str, window: int) -> str:
        tab = await self._app.move(ref, str(window))
        return f"Tab {ref} moved to window {window} as tab {tab.ref}."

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
            f"Scrolled {place['moved']} pixels to {place['y']} of {place['height']}; the view "
            f"shows {place['view']}. The scrolled area holds {place['links']} links, "
            f"{place['links'] - place['before']} newly loaded."
        )

    async def _click(self, args: dict[str, Any]) -> dict[str, Any]:
        ref, selector, words, n = _target(args, CONTROLS)
        element = await self._page.describe(ref, selector, words, n)
        if element is None:
            return text(MISSING)
        if element["submit"]:
            ref = ref or (await self._app.tab("")).ref
            return await self._approval.send(
                "safari_click",
                args,
                f"Click «{element['text']}» on {element['host']}, which submits its form.",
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
        preview = (
            f"Submit the form on {element['host']} to {element['action'] or 'the same page'}, "
            f"with {fields}."
        )
        return await self._approval.send(
            "safari_submit", args, preview, lambda: self._submit_now(ref, selector, words, n)
        )

    async def _submit_now(self, ref: str, selector: str, words: str, n: int) -> str:
        element = await self._page.submit(ref, selector, words, n)
        if element is None:
            return MISSING
        return f"Submitted the form on {element['host']}."

    async def _upload(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _absolute(args["path"])
        reason = await self._readable(path)
        if reason is not None:
            return text(reason)
        if not os.path.isfile(path):
            return text(f"{path} is no file.")
        if os.path.getsize(path) > UPLOAD_CAP:
            return text(f"Safari uploads files up to {UPLOAD_CAP // 1_000_000} MB.")
        data = await asyncio.to_thread(Path(path).read_bytes)
        name = Path(path).name
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        ref, selector, words, n = _target(args, "input[type=file]")
        placed = await self._page.upload(ref, selector, words, n, name, mime, data)
        if placed is None:
            return text(MISSING)
        if placed["kind"] == "drop":
            state = "took" if placed["handled"] else "left uncancelled"
            return text(
                f"Dropped {name} ({len(data)} bytes) on the element; the page {state} the "
                "drop event, and safari_read shows what it did with the file."
            )
        held = [(file["name"], file["size"]) for file in placed["files"]]
        if held != [(name, len(data))]:
            raise RuntimeError(f"The input holds {held} after the upload; expected {name}.")
        return text(f"The file input holds {name} ({len(data)} bytes).")

    async def _close(self, args: dict[str, Any]) -> dict[str, Any]:
        tab = await self._app.tab(args["tab"])
        if args.get("window", False):
            return text(await self._close_window_now(tab.ref))
        return text(await self._close_now(tab.ref))

    async def _close_now(self, ref: str) -> str:
        await self._app.close(ref)
        return f"Closed tab {ref}."

    async def _close_window_now(self, ref: str) -> str:
        await self._app.close_window(ref)
        return f"Closed the window of tab {ref}."

    async def _script(self, args: dict[str, Any]) -> dict[str, Any]:
        tab = await self._app.tab(args.get("tab", ""))
        answer = await self._app.page(tab.ref, args["code"])
        if len(answer) > RESULT_CAP:
            return text(f"{answer[:RESULT_CAP]}\n[{len(answer) - RESULT_CAP} more characters]")
        return text(answer or "The script ran; its value is empty.")


def _absolute(raw: str) -> str:
    """Returns the real path of `raw`, an absolute path."""
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        raise ValueError(f"{raw} is relative; Safari takes absolute paths.")
    return unicodedata.normalize("NFC", os.path.realpath(path))


def _target(args: dict[str, Any], selector: str) -> tuple[str, str, str, int]:
    """Returns the tab, selector, words and n of a page tool's arguments."""
    return (
        args.get("tab", ""),
        args.get("selector") or selector,
        args.get("text", ""),
        args.get("n", 0),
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
