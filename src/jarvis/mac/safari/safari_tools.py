"""The Safari tools: tabs, pages, bookmarks and the page actions."""

import asyncio
import mimetypes
import os
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jarvis.mac.checked_path import checked_path
from jarvis.mac.long_text import clip
from jarvis.mac.safari.safari_app import SafariApp
from jarvis.mac.safari.safari_args import (
    Bookmarks,
    Close,
    Element,
    Fill,
    Find,
    Links,
    Navigate,
    Open,
    Read,
    Script,
    Scroll,
    Send,
    Upload,
)
from jarvis.mac.safari.safari_bookmarks import SafariBookmarks
from jarvis.mac.safari.safari_page import SafariPage
from jarvis.tools import Act, SendApproval, Tool
from jarvis.tools.reply import EMPTY_SCHEMA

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
SAFE_OPEN = (
    "to: reading_list and to: mail change something of the owner's, and the safe setting closes "
    "them; to: tab opens the page."
)
WEB_ONLY = "Safari opens http and https addresses only."


class SafariTools:
    """The Safari tools.

    `tools()` returns a fresh list of every Safari tool. Every tool runs at once except a
    submit: a form's submit and a click on a submit control go through `approval`, whose preview
    names the site, the form's target and its filled fields. Opening and
    navigating take http and https addresses; a local file opens once `readable` returns None
    for its path, and `save_to` writes a new file once `writable` returns None for its path,
    the read and write rules of the file tools; any other answer is the tool's reply.
    `safari_upload` reads a file once `readable` returns None for its path.
    Page text, page source and JavaScript answers end at their character caps, the tab list at
    `TAB_CAP` tabs.
    """

    def __init__(
        self,
        app: SafariApp,
        page: SafariPage,
        bookmarks: SafariBookmarks,
        approval: SendApproval,
        readable: Callable[[str], str | None],
        writable: Callable[[str], str | None],
        safe: bool = False,
    ):
        self._safe = safe
        self._app = app
        self._page = page
        self._bookmarks = bookmarks
        self._approval = approval
        self._readable = readable
        self._writable = writable

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the Safari tools."""
        return [
            Tool(
                "safari_tabs",
                "Lists every tab of every Safari window.\n"
                "\n"
                "- Each line holds the window:tab name, the title and the URL.\n"
                "- The tab each window shows is marked.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._tabs,
                agents=True,
                reads=True,
            ),
            Tool(
                "safari_read",
                "Returns the title, the URL and the rendered text of a Safari tab's page.\n"
                "\n"
                "- `source` returns the HTML source in place of the rendered text.\n"
                "- `save_to` writes the HTML source to a new .html file inside the write folders.",
                Read,
                Act.LOOK,
                self._read,
                agents=True,
            ),
            Tool(
                "safari_find",
                "Lists the elements of a Safari page that match a CSS selector or hold some "
                "words.\n"
                "\n"
                "- Each line holds the element's n, tag, text, link, type, name, id and form.\n"
                "- A call with no selector lists links, buttons, fields and other controls.",
                Find,
                Act.LOOK,
                self._find,
                agents=True,
                reads=True,
            ),
            Tool(
                "safari_links",
                "Lists the links of a Safari page with their text and address.",
                Links,
                Act.LOOK,
                self._links,
                agents=True,
                reads=True,
            ),
            Tool(
                "safari_bookmarks",
                "Lists the owner's Safari bookmarks and reading list whose folder, title or "
                "address holds "
                "the query.\n"
                "\n"
                "- Each line holds the folder, title and address.",
                Bookmarks,
                Act.LOOK,
                self._bookmarks_search,
                agents=True,
                reads=True,
            ),
            Tool(
                "safari_open",
                "Opens a page in a new background tab of Jarvis's own Safari window and returns "
                "the tab's "
                "window:tab name.\n"
                "\n"
                "- The owner's front app keeps the front.\n"
                "- `url` opens an address, `search` runs the owner's search engine on some words, "
                "`path` "
                "opens a local .html, .htm or .pdf file inside the readable folders.\n"
                "- `to: reading_list` adds `url` to the owner's reading list.\n"
                "- `to: mail` opens a new Mail message holding the contents of `tab`; the owner "
                "sends it.",
                Open,
                Act.LOOK,
                self._open,
                agents=True,
            ),
            Tool(
                "safari_navigate",
                "Loads an address in a Safari tab, shows the tab, or moves it to another window.\n"
                "\n"
                "- `show` makes the tab the one its window shows.\n"
                "- `to_window` moves the tab to the end of another Safari window.",
                Navigate,
                Act.LOOK,
                self._navigate,
                agents=True,
            ),
            Tool(
                "safari_scroll",
                "Scrolls a Safari page to its top or bottom, to an element, or by a number of "
                "pixels.\n"
                "\n"
                "- The scrolled area is the element's scrolling container, or the page's main "
                "one.\n"
                "- The result holds the pixels moved, the scroll position, the scrolled area's "
                "height, "
                "the view height and how many links the area holds and newly loaded.",
                Scroll,
                Act.LOOK,
                self._scroll,
                agents=True,
            ),
            Tool(
                "safari_click",
                "Clicks an element of a Safari page: a link, a button, a tab or another control.\n"
                "\n"
                "- A click on a form's submit button is a submit and follows the two steps of "
                "`safari_submit`: the first call, without `confirm`, returns the preview and a "
                "code; a "
                "second call with `confirm` set to the code submits.",
                Send,
                Act.SEND,
                self._click,
            ),
            Tool(
                "safari_fill",
                "Types a value into a field of a Safari page: a text box, a text area, a rich-text "
                "message box or a menu.\n"
                "\n"
                "- The value replaces the field's contents.\n"
                "- The form stays unsent until `safari_submit` sends it.",
                Fill,
                Act.CHANGE,
                self._fill,
            ),
            Tool(
                "safari_submit",
                "Submits a form of a Safari page, picked as the form or its submit button.\n"
                "\n"
                "- The first call, without `confirm`, returns the form with its fields and a "
                "one-time "
                "code.\n"
                "- A second call with the same arguments and `confirm` set to the code submits.",
                Send,
                Act.SEND,
                self._submit,
            ),
            Tool(
                "safari_upload",
                "Gives a Safari page a local file through its file input.\n"
                "\n"
                "- A drop zone takes the file by a drop when the element picked is a drop zone.\n"
                "- The input is read back to confirm the file arrived.\n"
                "- The page receives the file as if the owner had chosen it; the form stays unsent "
                "until "
                "`safari_submit` sends it.\n"
                "- It works with Safari in the background.",
                Upload,
                Act.CHANGE,
                self._upload,
            ),
            Tool(
                "safari_close_tab",
                "Closes a Safari tab.\n\n- `window` closes the whole window that holds the tab.",
                Close,
                Act.LOOK,
                self._close,
                agents=True,
            ),
            Tool(
                "safari_js",
                "Runs JavaScript in a Safari page and returns the value of its last expression as "
                "text.",
                Script,
                Act.JUDGED,
                self._script,
            ),
        ]

    async def _tabs(self, args: dict) -> str:
        tabs = await self._app.tabs()
        if not tabs:
            return "Safari has no tab open."
        lines = [
            f"{tab.ref}{' (shown)' if tab.current else ''} {tab.title}: {tab.url}"
            for tab in tabs[:TAB_CAP]
        ]
        if len(tabs) > TAB_CAP:
            lines.append(f"{len(tabs) - TAB_CAP} more tabs follow.")
        return "\n".join(lines)

    async def _read(self, args: Read) -> str:
        if args.save_to:
            return await self._save(args.tab, args.save_to)
        tab, page = await (self._app.source if args.source else self._app.text)(args.tab)
        return f"{tab.ref} {tab.title}: {tab.url}\n\n{clip(page, args.max_chars)}"

    async def _find(self, args: Find) -> str:
        found = await self._page.find(args.tab, args.selector or CONTROLS, args.text, args.limit)
        lines = [f"{found['count']} elements match on {found['host']}."]
        lines += [_element(item) for item in found["items"]]
        return "\n".join(lines)

    async def _links(self, args: Links) -> str:
        found = await self._page.links(args.tab, args.limit)
        lines = [f"{found['count']} links on {found['host']}."]
        lines += [f"{item['text']}: {item['href']}" for item in found["items"]]
        return "\n".join(lines)

    async def _bookmarks_search(self, args: Bookmarks) -> str:
        found = self._bookmarks.search(args.query, args.limit)
        if not found:
            return "Safari holds no bookmark that matches."
        return "\n".join(f"{folder} | {title}: {url}" for folder, title, url in found)

    async def _save(self, ref: str, save_to: str) -> str:
        path = _absolute(save_to)
        if Path(path).suffix.lower() != ".html":
            return f"{path} takes the ending .html."
        checked_path(path, self._writable)
        if os.path.exists(path):
            raise ValueError(f"{path} already exists; pick a free name.")
        tab, page = await self._app.source(ref)
        Path(path).write_text(page, encoding="utf-8")
        return f"Saved the source of tab {tab.ref} ({len(page)} characters) to {path}."

    async def _open(self, args: Open) -> str:
        if self._safe and args.to != "tab":
            raise ValueError(SAFE_OPEN)
        if args.to == "mail":
            return await self._mail(args.tab)
        if args.to == "reading_list":
            return await self._reading_list(args)
        if args.search:
            tab = await self._app.search(args.search)
            return (
                f"Searching the web for {args.search} in tab {tab.ref} of Jarvis's own "
                f"Safari window.{await self._loaded(tab.ref, args.wait)}"
            )
        if args.path:
            return await self._open_file(args)
        if not args.url:
            return "safari_open takes a url, a search or a path."
        if urlsplit(args.url).scheme.lower() not in WEB:
            return WEB_ONLY
        tab = await self._app.open(args.url)
        return (
            f"Opened {tab.url} as tab {tab.ref} of Jarvis's own Safari window."
            f"{await self._loaded(tab.ref, args.wait)}"
        )

    async def _open_file(self, args: Open) -> str:
        path = _absolute(args.path)
        if Path(path).suffix.lower() not in FILES:
            return f"Safari opens local files that end in {', '.join(FILES)}."
        checked_path(path, self._readable)
        tab = await self._app.open(Path(path).as_uri())
        return (
            f"Opened {path} as tab {tab.ref} of Jarvis's own Safari window."
            f"{await self._loaded(tab.ref, args.wait)}"
        )

    async def _reading_list(self, args: Open) -> str:
        if urlsplit(args.url).scheme.lower() not in WEB:
            return WEB_ONLY
        await self._app.add_reading_list_item(args.url, args.title, args.preview)
        return f"Added {args.url} to the owner's reading list."

    async def _mail(self, ref: str) -> str:
        tab = await self._app.tab(ref)
        await self._app.email(tab.ref)
        return f"Mail holds a new message with the contents of tab {tab.ref}; the owner sends it."

    async def _loaded(self, ref: str, wait: float) -> str:
        """Returns the load report after `wait` seconds, empty when no wait is asked."""
        if not wait:
            return ""
        done = await self._page.wait(ref, wait)
        return " The page finished loading." if done else " The page is still loading."

    async def _navigate(self, args: Navigate) -> str:
        notes = []
        if args.url:
            if urlsplit(args.url).scheme.lower() not in WEB:
                return WEB_ONLY
            tab = await self._app.navigate(args.tab, args.url)
            loaded = await self._loaded(args.tab, args.wait)
            notes.append(f"Tab {tab.ref} is loading {args.url}.{loaded}")
        if args.show:
            tab = await self._app.show(args.tab)
            notes.append(f"Tab {tab.ref} is the tab its window shows.")
        if args.to_window is not None:
            tab = await self._app.move(args.tab, str(args.to_window))
            notes.append(f"Tab {args.tab} moved to window {args.to_window} as tab {tab.ref}.")
        return " ".join(notes) or "safari_navigate takes a url, show or to_window."

    async def _scroll(self, args: Scroll) -> str:
        place = await self._page.scroll(
            args.tab,
            args.to,
            args.by,
            args.selector or (CONTROLS if args.text else ""),
            args.text,
            args.n,
        )
        if place is None:
            return MISSING
        return (
            f"Scrolled {place['moved']} pixels to {place['y']} of {place['height']}; the view "
            f"shows {place['view']}. The scrolled area holds {place['links']} links, "
            f"{place['links'] - place['before']} newly loaded."
        )

    async def _click(self, args: Send) -> str | dict[str, Any]:
        ref, selector, words, n = _target(args, CONTROLS)
        element = await self._page.describe(ref, selector, words, n)
        if element is None:
            return MISSING
        if element["submit"]:
            ref = ref or (await self._app.tab("")).ref
            return await self._approval.send(
                "safari_click",
                {"confirm": args.confirm},
                f"Click «{element['text']}» on {element['host']}, which submits its form.",
                lambda: self._click_now(ref, selector, words, n),
            )
        return await self._click_now(ref, selector, words, n)

    async def _click_now(self, ref: str, selector: str, words: str, n: int) -> str:
        element = await self._page.click(ref, selector, words, n)
        if element is None:
            return MISSING
        return f"Clicked {_element(element)}"

    async def _fill(self, args: Fill) -> str:
        ref, selector, words, n = _target(args, FIELDS)
        element = await self._page.fill(ref, selector, words, n, args.value)
        if element is None:
            return MISSING
        return f"Filled {_element(element)}"

    async def _submit(self, args: Send) -> str | dict[str, Any]:
        ref, selector, words, n = _target(args, FORMS)
        element = await self._page.describe(ref, selector, words, n)
        if element is None:
            return MISSING
        ref = ref or (await self._app.tab("")).ref
        fields = ", ".join(element["fields"]) or "no filled fields"
        preview = (
            f"Submit the form on {element['host']} to {element['action'] or 'the same page'}, "
            f"with {fields}."
        )
        return await self._approval.send(
            "safari_submit",
            {"confirm": args.confirm},
            preview,
            lambda: self._submit_now(ref, selector, words, n),
        )

    async def _submit_now(self, ref: str, selector: str, words: str, n: int) -> str:
        element = await self._page.submit(ref, selector, words, n)
        if element is None:
            return MISSING
        return f"Submitted the form on {element['host']}."

    async def _upload(self, args: Upload) -> str:
        path = checked_path(_absolute(args.path), self._readable)
        if not os.path.isfile(path):
            return f"{path} is no file."
        if os.path.getsize(path) > UPLOAD_CAP:
            return f"Safari uploads files up to {UPLOAD_CAP // 1_000_000} MB."
        data = await asyncio.to_thread(Path(path).read_bytes)
        name = Path(path).name
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        ref, selector, words, n = _target(args, "input[type=file]")
        placed = await self._page.upload(ref, selector, words, n, name, mime, data)
        if placed is None:
            return MISSING
        if placed["kind"] == "drop":
            state = "took" if placed["handled"] else "left uncancelled"
            return (
                f"Dropped {name} ({len(data)} bytes) on the element; the page {state} the "
                "drop event, and safari_read shows what it did with the file."
            )
        held = [(file["name"], file["size"]) for file in placed["files"]]
        if held != [(name, len(data))]:
            raise RuntimeError(f"The input holds {held} after the upload; expected {name}.")
        return f"The file input holds {name} ({len(data)} bytes)."

    async def _close(self, args: Close) -> str:
        tab = await self._app.tab(args.tab)
        if args.window:
            await self._app.close_window(tab.ref)
            return f"Closed the window of tab {tab.ref}."
        await self._app.close(tab.ref)
        return f"Closed tab {tab.ref}."

    async def _script(self, args: Script) -> str:
        tab = await self._app.tab(args.tab)
        answer = await self._app.page(tab.ref, args.code)
        return clip(answer, RESULT_CAP) or "The script ran; its value is empty."


def _absolute(raw: str) -> str:
    """Returns the real path of `raw`, an absolute path."""
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        raise ValueError(f"{raw} is relative; Safari takes absolute paths.")
    return unicodedata.normalize("NFC", os.path.realpath(path))


def _target(args: Element, selector: str) -> tuple[str, str, str, int]:
    """Returns the tab, selector, words and n of a page tool's arguments."""
    return args.tab, args.selector or selector, args.text, args.n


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
