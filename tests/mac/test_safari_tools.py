from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from jarvis.mac.safari_tab import SafariTab
from jarvis.mac.safari_tools import WEB_ONLY, SafariTools
from jarvis.sdk.tool_reply import text

TAB = SafariTab(window=7, tab=2, title="Shop", url="https://shop.example/cart", current=True)


def element(
    text: str, tag: str = "button", type_: str = "button", method: str = "", href: str = ""
) -> dict:
    """Returns a page element as `SafariPage` describes it."""
    return {
        "n": 0,
        "tag": tag,
        "text": text,
        "href": href,
        "type": type_,
        "name": "",
        "id": "",
        "host": "shop.example",
        "submit": type_ == "submit",
        "method": method,
        "action": "https://shop.example/pay" if method else "",
        "fields": ["card", "password"] if method else [],
    }


class FakeApp:
    """Stand-in for `SafariApp` over one tab, recording closes, page code and ownership."""

    def __init__(self, owned: bool = False, page_text: str = "Basket"):
        self._owned = owned
        self._page_text = page_text
        self.closed: list[str] = []
        self.codes: list[tuple[str, str]] = []
        self.loaded: list[str] = []
        self.events: list[tuple] = []

    async def tab(self, ref: str) -> SafariTab:
        """Returns the one tab."""
        return TAB

    async def text(self, ref: str) -> tuple[SafariTab, str]:
        """Returns the tab and its text."""
        return TAB, self._page_text

    async def page(self, ref: str, code: str) -> str:
        """Records the code and returns its value."""
        self.codes.append((ref, code))
        return "3"

    async def close(self, ref: str):
        """Records the close."""
        self.closed.append(ref)

    def owns(self, tab: SafariTab) -> bool:
        """Returns the scripted ownership."""
        return self._owned

    async def open(self, url: str) -> SafariTab:
        """Records the address and returns the one tab."""
        self.loaded.append(url)
        return TAB

    async def navigate(self, ref: str, url: str) -> SafariTab:
        """Records the address and returns the one tab."""
        self.loaded.append(url)
        return TAB

    def owns_window(self, window: int) -> bool:
        """Returns the scripted ownership."""
        return self._owned

    async def source(self, ref: str) -> tuple[SafariTab, str]:
        """Returns the tab and its source."""
        return TAB, "<html>Basket</html>"

    async def show(self, ref: str) -> SafariTab:
        """Records the show and returns the one tab."""
        self.events.append(("show", ref))
        return TAB

    async def move(self, ref: str, window: str) -> SafariTab:
        """Records the move and returns the tab in its new window."""
        self.events.append(("move", ref, window))
        return TAB.model_copy(update={"window": int(window), "tab": 5})

    async def close_window(self, ref: str):
        """Records the close of the window."""
        self.events.append(("close_window", ref))

    async def add_reading_list_item(self, url: str, title: str, preview: str):
        """Records the reading list add."""
        self.events.append(("reading_list", url, title, preview))

    async def search(self, query: str) -> SafariTab:
        """Records the search and returns the one tab."""
        self.events.append(("search", query))
        return TAB

    async def email(self, ref: str):
        """Records the email of the tab."""
        self.events.append(("email", ref))


class FakePage:
    """Stand-in for `SafariPage` that describes one scripted element and records clicks."""

    def __init__(self, target: dict | None):
        self._target = target
        self.waits: list[tuple[str, float]] = []
        self.clicks: list[tuple[str, str, str, int]] = []
        self.submits: list[tuple[str, str, str, int]] = []

    async def wait(self, ref: str, seconds: float) -> bool:
        """Records the wait and reports the page complete."""
        self.waits.append((ref, seconds))
        return True

    async def describe(self, ref: str, selector: str, text: str, n: int) -> dict | None:
        """Returns the scripted element."""
        return self._target

    async def click(self, ref: str, selector: str, text: str, n: int) -> dict | None:
        """Records the click and returns the element."""
        self.clicks.append((ref, selector, text, n))
        return self._target

    async def submit(self, ref: str, selector: str, text: str, n: int) -> dict | None:
        """Records the submit and returns the element."""
        self.submits.append((ref, selector, text, n))
        return self._target


class Gate:
    """Stand-in for the approval gate's `stage` that keeps each readback and run."""

    def __init__(self):
        self.staged: list[tuple[str, Callable[[], Awaitable[str]]]] = []

    async def send(
        self, tool: str, args: dict[str, Any], preview: str, run: Callable[[], Awaitable[str]]
    ) -> dict[str, Any]:
        """Keeps the action and answers a staged reply."""
        self.staged.append((preview, run))
        return text(f"Staged as A-{len(self.staged)}")


def tools(
    app: FakeApp, page: FakePage, gate: Gate, root: Path = Path("/granted")
) -> SafariTools:
    """Builds `SafariTools` over the fakes; the rules grant the paths under `root`."""

    async def readable(path: str) -> str | None:
        return None if path.startswith(str(root)) else f"{path} lies outside the read folders."

    async def writable(path: str) -> str | None:
        return None if path.startswith(str(root)) else f"{path} lies outside the write folders."

    return SafariTools(app, page, None, gate, readable, writable)


async def call(hands: SafariTools, name: str, args: dict) -> str:
    """Runs the tool named `name` and returns its text."""
    definition = next(item for item in hands.tools() if item.name == name)
    return (await definition.handler(args))["content"][0]["text"]


async def test_a_plain_click_runs_at_once():
    page, gate = FakePage(element("Next page", tag="a", type_="")), Gate()
    reply = await call(tools(FakeApp(), page, gate), "safari_click", {"text": "Next"})
    assert reply.startswith("Clicked")
    assert len(page.clicks) == 1 and gate.staged == []


async def test_a_submit_control_click_stages_and_clicks_after_the_yes():
    page, gate = FakePage(element("Pay now", type_="submit", method="post")), Gate()
    reply = await call(tools(FakeApp(), page, gate), "safari_click", {"text": "x"})
    assert reply.startswith("Staged as A-1")
    assert page.clicks == []
    readback, run = gate.staged[0]
    assert readback == "Click «Pay now» on shop.example, which submits its form."
    await run()
    assert page.clicks == [("7:2", page.clicks[0][1], "x", 0)]


async def test_every_other_click_runs_at_once():
    for target in (
        element("Place order"),
        element("Continue", method="post"),
        element("Notes", tag="a", type_="", href="file:///Users/alex/notes.txt"),
        element("Message", tag="a", type_=""),
    ):
        page, gate = FakePage(target), Gate()
        reply = await call(tools(FakeApp(), page, gate), "safari_click", {"text": "x"})
        assert reply.startswith("Clicked") and gate.staged == []


async def test_submit_stages_with_host_action_and_field_names():
    page, gate = FakePage(element("Pay", type_="submit", method="post")), Gate()
    await call(tools(FakeApp(), page, gate), "safari_submit", {"tab": "7:2"})
    readback, run = gate.staged[0]
    assert readback == (
        "Submit the form on shop.example to https://shop.example/pay, with card, password."
    )
    assert page.submits == []
    assert await run() == "Submitted the form on shop.example."


async def test_close_runs_at_once_in_every_window():
    for owned in (True, False):
        app, gate = FakeApp(owned=owned), Gate()
        await call(tools(app, FakePage(None), gate), "safari_close_tab", {"tab": "7:2"})
        assert app.closed == ["7:2"] and gate.staged == []


async def test_javascript_runs_at_once_and_answers_its_value():
    app, gate = FakeApp(), Gate()
    reply = await call(tools(app, FakePage(None), gate), "safari_js", {"code": "1+2"})
    assert reply == "3"
    assert app.codes == [("7:2", "1+2")] and gate.staged == []


async def test_open_and_navigate_take_web_addresses_only():
    app = FakeApp()
    hands = tools(app, FakePage(None), Gate())
    for url in ("file:///Users/alex/.ssh/id_ed25519", "javascript:alert(document.cookie)"):
        assert await call(hands, "safari_open", {"url": url}) == WEB_ONLY
        assert await call(hands, "safari_navigate", {"tab": "7:2", "url": url}) == WEB_ONLY
    await call(hands, "safari_open", {"url": "https://arxiv.org"})
    assert app.loaded == ["https://arxiv.org"]


async def test_read_caps_the_page_text():
    app = FakeApp(page_text="abcdef")
    reply = await call(tools(app, FakePage(None), Gate()), "safari_read", {"max_chars": 4})
    assert reply.endswith("abcd\n[2 more characters]")


async def test_read_source_returns_the_html():
    reply = await call(tools(FakeApp(), FakePage(None), Gate()), "safari_read", {"source": True})
    assert reply.endswith("<html>Basket</html>")


async def test_save_to_writes_the_source_inside_the_write_folders(tmp_path):
    root = tmp_path.resolve()
    hands = tools(FakeApp(), FakePage(None), Gate(), root)
    target = root / "page.html"
    reply = await call(hands, "safari_read", {"save_to": str(target)})
    assert target.read_text() == "<html>Basket</html>"
    assert reply == f"Saved the source of tab 7:2 (19 characters) to {target}."
    assert "already exists" in await call(hands, "safari_read", {"save_to": str(target)})
    assert "write folders" in await call(hands, "safari_read", {"save_to": "/elsewhere/a.html"})
    assert "ending .html" in await call(hands, "safari_read", {"save_to": str(root / "a.txt")})


async def test_reading_list_search_and_wait_run_at_once():
    app, page, gate = FakeApp(), FakePage(None), Gate()
    hands = tools(app, page, gate)
    reply = await call(
        hands,
        "safari_open",
        {"to": "reading_list", "url": "https://example.com", "title": "Example"},
    )
    assert reply == "Added https://example.com to the owner's reading list."
    await call(hands, "safari_open", {"search": "landau", "wait": 5})
    assert app.events == [
        ("reading_list", "https://example.com", "Example", ""),
        ("search", "landau"),
    ]
    assert page.waits == [("7:2", 5)] and gate.staged == []
    assert await call(hands, "safari_open", {"to": "reading_list", "url": "file:///x"}) == WEB_ONLY


async def test_email_of_the_page_opens_a_mail_message_at_once():
    app, gate = FakeApp(owned=True), Gate()
    await call(tools(app, FakePage(None), gate), "safari_open", {"to": "mail", "tab": "7:2"})
    assert app.events == [("email", "7:2")] and gate.staged == []


async def test_a_local_file_opens_under_the_read_rules(tmp_path):
    root = tmp_path.resolve()
    app = FakeApp()
    hands = tools(app, FakePage(None), Gate(), root)
    page = root / "a.html"
    await call(hands, "safari_open", {"path": str(page)})
    assert app.loaded == [page.as_uri()]
    assert "read folders" in await call(hands, "safari_open", {"path": "/elsewhere/a.html"})
    assert "end in" in await call(hands, "safari_open", {"path": str(root / "key.pem")})


async def test_show_and_move_run_at_once():
    app, gate = FakeApp(owned=False), Gate()
    hands = tools(app, FakePage(None), gate)
    await call(hands, "safari_navigate", {"tab": "7:2", "show": True})
    reply = await call(hands, "safari_navigate", {"tab": "7:2", "to_window": 9})
    assert reply == "Tab 7:2 moved to window 9 as tab 9:5."
    assert app.events == [("show", "7:2"), ("move", "7:2", "9")] and gate.staged == []


async def test_close_window_runs_at_once_in_every_window():
    for owned in (True, False):
        app, gate = FakeApp(owned=owned), Gate()
        await call(
            tools(app, FakePage(None), gate), "safari_close_tab", {"tab": "7:2", "window": True}
        )
        assert app.events == [("close_window", "7:2")] and gate.staged == []


class UploadPage:
    """Stand-in for `SafariPage` that records an upload and answers a scripted placement."""

    def __init__(self, placed: dict | None):
        self._placed = placed
        self.uploads: list[tuple] = []

    async def upload(
        self, ref: str, selector: str, text: str, n: int, name: str, mime: str, data: bytes
    ) -> dict | None:
        """Records the upload and returns the scripted placement."""
        self.uploads.append((ref, selector, name, mime, data))
        return self._placed


def upload_tools(page: UploadPage, root: Path) -> SafariTools:
    return tools(FakeApp(), page, Gate(), root)


async def test_upload_sends_the_file_and_confirms_the_input_holds_it(tmp_path):
    (tmp_path / "cv.pdf").write_bytes(b"%PDF-1")
    placed = {"kind": "input", "files": [{"name": "cv.pdf", "size": 6}]}
    page = UploadPage(placed)
    reply = await call(
        upload_tools(page, tmp_path), "safari_upload", {"path": str(tmp_path / "cv.pdf")}
    )
    assert reply == "The file input holds cv.pdf (6 bytes)."
    assert page.uploads == [("", "input[type=file]", "cv.pdf", "application/pdf", b"%PDF-1")]


async def test_upload_answers_the_mismatch_of_the_input_read_back(tmp_path):
    (tmp_path / "cv.pdf").write_bytes(b"%PDF-1")
    page = UploadPage({"kind": "input", "files": []})
    reply = await call(
        upload_tools(page, tmp_path), "safari_upload", {"path": str(tmp_path / "cv.pdf")}
    )
    assert reply.startswith("The input holds []")


async def test_upload_reports_a_drop(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"hi")
    page = UploadPage({"kind": "drop", "files": [{"name": "a.txt", "size": 2}], "handled": True})
    reply = await call(
        upload_tools(page, tmp_path),
        "safari_upload",
        {"path": str(tmp_path / "a.txt"), "selector": ".zone"},
    )
    assert reply.startswith("Dropped a.txt (2 bytes)") and "took" in reply
    assert page.uploads[0][1] == ".zone"


async def test_upload_reads_only_what_the_rules_grant(tmp_path):
    page = UploadPage(None)
    reply = await call(
        upload_tools(page, tmp_path / "granted"), "safari_upload", {"path": str(tmp_path / "x")}
    )
    assert "outside the read folders" in reply and page.uploads == []
