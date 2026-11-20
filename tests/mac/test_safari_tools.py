from collections.abc import Awaitable, Callable
from pathlib import Path

from jarvis.mac.safari_tab import SafariTab
from jarvis.mac.safari_tools import WEB_ONLY, SafariTools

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

    def stage(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Keeps the action and returns its id."""
        self.staged.append((readback, run))
        return f"A-{len(self.staged)}"


def tools(
    app: FakeApp, page: FakePage, gate: Gate, root: Path = Path("/granted")
) -> SafariTools:
    """Builds `SafariTools` over the fakes; the rules grant the paths under `root`."""

    async def readable(path: str) -> str | None:
        return None if path.startswith(str(root)) else f"{path} lies outside the read folders."

    async def writable(path: str) -> str | None:
        return None if path.startswith(str(root)) else f"{path} lies outside the write folders."

    return SafariTools(app, page, None, gate.stage, "Denis", readable, writable)


async def call(hands: SafariTools, name: str, args: dict) -> str:
    """Runs the tool named `name` and returns its text."""
    definition = next(item for item in hands.tools() if item.name == name)
    return (await definition.handler(args))["content"][0]["text"]


async def test_a_plain_click_runs_at_once():
    page, gate = FakePage(element("Next page", tag="a", type_="")), Gate()
    reply = await call(tools(FakeApp(), page, gate), "safari_click", {"text": "Next"})
    assert reply.startswith("Clicked")
    assert len(page.clicks) == 1 and gate.staged == []


async def test_weighty_and_post_form_clicks_stage_and_click_after_the_yes():
    for target in (
        element("Place order"),
        element("Continue", method="post"),
        element("Notes", tag="a", type_="", href="file:///Users/alex/notes.txt"),
    ):
        page, gate = FakePage(target), Gate()
        reply = await call(tools(FakeApp(), page, gate), "safari_click", {"text": "x"})
        assert reply.startswith("Staged as A-1")
        assert page.clicks == []
        readback, run = gate.staged[0]
        assert "shop.example" in readback
        await run()
        assert page.clicks == [("7:2", page.clicks[0][1], "x", 0)]


async def test_opening_a_composer_clicks_and_every_send_stages():
    for label in ("Message", "Send a message to Ana"):
        page, gate = FakePage(element(label, tag="a", type_="")), Gate()
        reply = await call(tools(FakeApp(), page, gate), "safari_click", {"text": label})
        assert reply.startswith("Clicked") and gate.staged == []
    for target in (
        element("Send"),
        element("Send now"),
        element("Message", type_="submit", method="post"),
    ):
        page, gate = FakePage(target), Gate()
        reply = await call(tools(FakeApp(), page, gate), "safari_click", {"text": "x"})
        assert reply.startswith("Staged") and page.clicks == []


async def test_submit_stages_with_host_action_and_field_names():
    page, gate = FakePage(element("Pay", type_="submit", method="post")), Gate()
    await call(tools(FakeApp(), page, gate), "safari_submit", {"tab": "7:2"})
    readback, run = gate.staged[0]
    assert readback == (
        "submit the form on shop.example to https://shop.example/pay, with card, password"
    )
    assert page.submits == []
    assert await run() == "Submitted the form on shop.example."


async def test_close_is_immediate_in_jarvis_window_and_staged_elsewhere():
    own, gate = FakeApp(owned=True), Gate()
    await call(tools(own, FakePage(None), gate), "safari_close_tab", {"tab": "7:2"})
    assert own.closed == ["7:2"] and gate.staged == []
    theirs = FakeApp(owned=False)
    await call(tools(theirs, FakePage(None), gate), "safari_close_tab", {"tab": "7:2"})
    assert theirs.closed == []
    assert gate.staged[0][0] == "close the Safari tab «Shop» (https://shop.example/cart)"


async def test_javascript_stages_with_its_code_and_answers_its_value():
    app, gate = FakeApp(), Gate()
    await call(tools(app, FakePage(None), gate), "safari_js", {"code": "1+2"})
    readback, run = gate.staged[0]
    assert readback == "run JavaScript in the Safari tab «Shop» on shop.example: 1+2"
    assert app.codes == []
    assert await run() == "3"
    assert app.codes == [("7:2", "1+2")]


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


async def test_email_of_the_page_stages_and_opens_a_mail_message_after_the_yes():
    app, gate = FakeApp(owned=True), Gate()
    await call(tools(app, FakePage(None), gate), "safari_open", {"to": "mail", "tab": "7:2"})
    readback, run = gate.staged[0]
    assert readback == (
        "email the contents of the Safari tab «Shop» (https://shop.example/cart) in a new Mail "
        "message"
    )
    assert app.events == []
    await run()
    assert app.events == [("email", "7:2")]


async def test_a_local_file_opens_under_the_read_rules(tmp_path):
    root = tmp_path.resolve()
    app = FakeApp()
    hands = tools(app, FakePage(None), Gate(), root)
    page = root / "a.html"
    await call(hands, "safari_open", {"path": str(page)})
    assert app.loaded == [page.as_uri()]
    assert "read folders" in await call(hands, "safari_open", {"path": "/elsewhere/a.html"})
    assert "end in" in await call(hands, "safari_open", {"path": str(root / "key.pem")})


async def test_show_runs_at_once_and_a_move_stages_outside_jarvis_windows():
    app, gate = FakeApp(owned=True), Gate()
    hands = tools(app, FakePage(None), gate)
    await call(hands, "safari_navigate", {"tab": "7:2", "show": True})
    reply = await call(hands, "safari_navigate", {"tab": "7:2", "to_window": 9})
    assert reply == "Tab 7:2 moved to window 9 as tab 9:5."
    assert app.events == [("show", "7:2"), ("move", "7:2", "9")] and gate.staged == []
    theirs = FakeApp(owned=False)
    move = {"tab": "7:2", "to_window": 9}
    await call(tools(theirs, FakePage(None), gate), "safari_navigate", move)
    assert theirs.events == []
    assert gate.staged[0][0] == (
        "move the Safari tab «Shop» (https://shop.example/cart) to window 9"
    )
    await gate.staged[0][1]()
    assert theirs.events == [("move", "7:2", "9")]


async def test_close_window_is_immediate_in_jarvis_window_and_staged_elsewhere():
    own, gate = FakeApp(owned=True), Gate()
    await call(
        tools(own, FakePage(None), gate), "safari_close_tab", {"tab": "7:2", "window": True}
    )
    assert own.events == [("close_window", "7:2")] and gate.staged == []
    theirs = FakeApp(owned=False)
    await call(
        tools(theirs, FakePage(None), gate), "safari_close_tab", {"tab": "7:2", "window": True}
    )
    assert theirs.events == []
    assert gate.staged[0][0] == (
        "close the Safari window that holds the tab «Shop» (https://shop.example/cart)"
    )
