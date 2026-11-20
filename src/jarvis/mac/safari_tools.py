"""The Safari tools of a worker: tabs, pages, bookmarks and the staged page actions."""

import os
import re
import unicodedata
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.safari_app import SafariApp
from jarvis.mac.safari_bookmarks import SafariBookmarks
from jarvis.mac.safari_page import SafariPage
from jarvis.mac.tool_reply import LIMIT, STAGED, guarded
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
WEIGHTY = re.compile(
    r"\b(pay|buy|order|checkout|check out|purchase|post|send|publish|delete|confirm|submit)",
    re.IGNORECASE,
)
COMPOSER = re.compile(r"^(message|send a message\b.*)$", re.IGNORECASE)
MISSING = "No element of the page matches; safari_find lists the elements with their n."
WEB = ("http", "https")
PAGE_SCHEMES = ("", "http", "https", "javascript")
FILES = (".html", ".htm", ".pdf")
WEB_ONLY ="Safari opens http and https addresses only."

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
    "Lists every tab of every Safari window: its window:tab name, title and URL, and which tab "
    "each window shows.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

READ = (
    "safari_read",
    "Returns the title, the URL and the rendered text of a Safari tab's page, or its HTML "
    "source with `source`. `save_to` writes the HTML source to a new .html file inside the "
    "task's write folders.",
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
    "Opens a page as a new tab of Jarvis's own Safari window, in the background, and returns "
    "the tab's window:tab name; the owner's front app keeps the front. `url` opens an address, "
    "`search` runs the owner's search engine on some words, `path` opens a local .html, .htm "
    "or .pdf file the task may read. `to: reading_list` adds `url` to the owner's reading list, "
    "and `to: mail` stages a new Mail message that holds the contents of `tab`, for the "
    "owner's yes; the owner sends the message.",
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
    "Loads an address in a Safari tab, makes the tab the one its window shows with `show`, or "
    "moves the tab to the end of another Safari window with `to_window`. A move of a tab "
    "outside Jarvis's own window, or into another window, stages for the owner's yes.",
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
    "Scrolls a Safari page to its top or bottom, to an element, or by a number of pixels, and "
    "returns the pixels moved, the scroll position, the scrolled area's height, the view height "
    "and how many links the area holds and newly loaded. The scrolled area is the element's "
    "scrolling container, or the page's main one.",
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
    "Types a value into a field of a Safari page: a text box, a text area, a rich-text message "
    "box or a menu; the value replaces the field's contents. The form "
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
    "Closes a Safari tab, or with `window` the whole window that holds it. Tabs and windows "
    "of Jarvis's own window close at once; any other tab or window stages for the owner's yes.",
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

    `tools()` returns a fresh list of every Safari tool. Reads, opening, web searches, reading
    list adds, showing a tab, navigating, scrolling, filling and plain clicks run at once.
    `stage(readback, run)` takes a submit, a click whose element buys, pays, orders, posts,
    sends, publishes, deletes, confirms or submits a form, a click on a link outside http,
    https and the page's own script, the close of a tab or window outside Jarvis's own window,
    the move of a tab between windows when either window lies outside Jarvis's own, an email of
    a page's contents, and any JavaScript, and its id comes back to the worker. Opening and
    navigating take http and https addresses; a local file opens once `readable` returns None
    for its path, and `save_to` writes a new file once `writable` returns None for its path,
    the read and write rules of the task's file tools; any other answer is the tool's reply.
    Page text, page source and JavaScript answers end at their character caps, the tab list at
    `TAB_CAP` tabs.
    """

    def __init__(
        self,
        app: SafariApp,
        page: SafariPage,
        bookmarks: SafariBookmarks,
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        owner_label: str,
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
    ):
        self._app = app
        self._page = page
        self._bookmarks = bookmarks
        self._stage = stage
        self._owner = owner_label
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
        return self._staged(
            f"email the contents of the Safari tab «{tab.title}» ({tab.url}) in a new Mail "
            "message",
            lambda: self._mail_now(tab.ref),
        )

    async def _mail_now(self, ref: str) -> str:
        await self._app.email(ref)
        return f"Mail holds a new message with the contents of tab {ref}; the owner sends it."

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
        tab = await self._app.tab(ref)
        if self._app.owns(tab) and self._app.owns_window(window):
            return await self._move_now(ref, window)
        return self._staged_text(
            f"move the Safari tab «{tab.title}» ({tab.url}) to window {window}",
            lambda: self._move_now(ref, window),
        )

    async def _move_now(self, ref: str, window: int) -> str:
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
        if args.get("window", False):
            if self._app.owns(tab):
                return text(await self._close_window_now(tab.ref))
            return self._staged(
                f"close the Safari window that holds the tab «{tab.title}» ({tab.url})",
                lambda: self._close_window_now(tab.ref),
            )
        if self._app.owns(tab):
            return text(await self._close_now(tab.ref))
        return self._staged(
            f"close the Safari tab «{tab.title}» ({tab.url})", lambda: self._close_now(tab.ref)
        )

    async def _close_now(self, ref: str) -> str:
        await self._app.close(ref)
        return f"Closed tab {ref}."

    async def _close_window_now(self, ref: str) -> str:
        await self._app.close_window(ref)
        return f"Closed the window of tab {ref}."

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
        return text(self._staged_text(readback, run))

    def _staged_text(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        action_id = self._stage(readback, run)
        return STAGED.format(id=action_id, owner=self._owner, readback=readback)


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
        or (WEIGHTY.search(words) is not None and not opens_composer(element))
    )


def opens_composer(element: dict[str, Any]) -> bool:
    """Returns whether `element` is a plain control labelled "Message" or "Send a message ..."."""
    return COMPOSER.match(element["text"].strip()) is not None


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
