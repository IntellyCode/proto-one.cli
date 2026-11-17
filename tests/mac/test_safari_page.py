import json

from jarvis.mac.safari_page import CLICK, PRELUDE, SafariPage


class FakeApp:
    """Stand-in for `SafariApp` that records page code and answers a scripted value."""

    def __init__(self, answer: str):
        self._answer = answer
        self.codes: list[tuple[str, str]] = []

    async def page(self, ref: str, code: str) -> str:
        """Records the code and returns the scripted answer."""
        self.codes.append((ref, code))
        return self._answer


async def test_the_query_reaches_the_page_as_a_json_literal():
    element = {"n": 0, "tag": "a", "text": "Next"}
    app = FakeApp(json.dumps(element))
    words = 'Next"); alert("x'
    assert await SafariPage(app).click("7:1", "a", words, 0) == element
    query = json.dumps({"selector": "a", "text": words, "n": 0})
    assert app.codes == [("7:1", f"(function(q){{{PRELUDE}{CLICK}}})({query})")]


async def test_wait_polls_the_load_state_until_complete():
    app = FakeApp("loading")
    assert await SafariPage(app).wait("7:1", 0) is False
    assert app.codes == [("7:1", "document.readyState")]
    assert await SafariPage(FakeApp("complete")).wait("7:1", 5) is True


async def test_no_matching_element_answers_none():
    assert await SafariPage(FakeApp("null")).describe("", "button", "Pay", 0) is None
