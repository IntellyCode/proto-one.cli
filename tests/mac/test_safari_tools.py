from collections.abc import Awaitable, Callable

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


class FakePage:
    """Stand-in for `SafariPage` that describes one scripted element and records clicks."""

    def __init__(self, target: dict | None):
        self._target = target
        self.clicks: list[tuple[str, str, str, int]] = []
        self.submits: list[tuple[str, str, str, int]] = []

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


def tools(app: FakeApp, page: FakePage, gate: Gate) -> SafariTools:
    """Builds `SafariTools` over the fakes."""
    return SafariTools(app, page, None, gate.stage, "Denis")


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
