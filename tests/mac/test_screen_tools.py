from jarvis.mac.screen.screen_tools import ScreenTools
from jarvis.mac.screen.window_info import WindowInfo
from tests.fakes.served import served

MAIL = WindowInfo(
    app="Mail",
    bundle_id="com.apple.mail",
    pid=42,
    title="Re: Budget",
    window_id=7,
    bounds=(0.0, 0.0, 1200.0, 800.0),
)


class FakeWindows:
    """Stand-in for `WindowFinder` that answers the configured window and records each call."""

    def __init__(self, window: WindowInfo | None = MAIL):
        self._window = window
        self.calls = 0

    async def front(self) -> WindowInfo | None:
        """Records the call and returns the configured window."""
        self.calls += 1
        return self._window


class FakeShot:
    """Stand-in for `ScreenShot` that returns the configured capture or raises it."""

    def __init__(
        self,
        data: str = "ZmFrZQ==",
        size: tuple[int, int] = (1200, 800),
        error: Exception | None = None,
    ):
        self._data = data
        self._size = size
        self._error = error
        self.calls: list[tuple[WindowInfo | None, str]] = []

    async def take(self, window: WindowInfo | None, scope: str) -> tuple[str, int, int]:
        """Records the call and returns the capture, or raises the configured error."""
        self.calls.append((window, scope))
        if self._error is not None:
            raise self._error
        width, height = self._size
        return self._data, width, height


class FakeTyper:
    """Stand-in for `TextTyper` that records each paste and each copy and returns a sentence."""

    def __init__(self, line: str = "Typed 17 characters into Mail."):
        self._line = line
        self.calls: list[tuple[str, str | None]] = []
        self.copies: list[str] = []

    async def put_front(self, text: str) -> str:
        """Records the call with no app and returns the configured sentence."""
        self.calls.append((text, None))
        return self._line

    async def copy(self, text: str):
        """Records the text of the copy."""
        self.copies.append(text)


def screen_tools(
    windows: FakeWindows | None = None,
    shot: FakeShot | None = None,
    typer: FakeTyper | None = None,
) -> ScreenTools:
    return ScreenTools(windows or FakeWindows(), shot or FakeShot(), typer or FakeTyper(), "Alex")


def find(screen: ScreenTools, name: str):
    return next(definition for definition in served(screen.tools()) if definition.name == name)


async def test_look_at_screen_shows_the_caption_and_the_capture():
    shot = FakeShot()
    screen = screen_tools(shot=shot)
    window = await find(screen, "look_at_screen").handler({"reason": "what is there"})
    display = await find(screen, "look_at_screen").handler(
        {"reason": "what is there", "scope": "screen"}
    )

    assert shot.calls == [(MAIL, "window"), (MAIL, "screen")]
    assert window["content"] == [
        {
            "type": "text",
            "text": "Mail is in front with the window «Re: Budget»; this is its window, 1200 "
            "by 800 pixels.",
        },
        {"type": "image", "data": "ZmFrZQ==", "mimeType": "image/jpeg"},
    ]
    assert display["content"][0]["text"] == (
        "Mail is in front with the window «Re: Budget»; this is the whole display, 1200 by "
        "800 pixels."
    )


async def test_type_text_pastes_at_the_front_and_the_set_serves_three_tools():
    typer = FakeTyper()
    screen = screen_tools(typer=typer)
    paste = find(screen, "type_text")
    pasted = await paste.handler({"text": "Dear Anna,"})
    await find(screen, "copy_text").handler({"text": "hello"})

    assert [definition.name for definition in screen.tools()] == [
        "look_at_screen",
        "type_text",
        "copy_text",
    ]
    assert paste.input_schema["required"] == ["text"]
    assert typer.calls == [("Dear Anna,", None)]
    assert pasted["content"][0]["text"] == "Typed 17 characters into Mail."
    assert typer.copies == ["hello"]


def test_both_text_schemas_take_at_least_one_character():
    screen = screen_tools()
    for name in ("type_text", "copy_text"):
        assert find(screen, name).input_schema["properties"]["text"]["minLength"] == 1


async def test_a_failed_window_look_answers_the_error_line_and_the_tool_stays_usable():
    shot = FakeShot(error=RuntimeError("The capture failed (boom); look_at_screen again to retry."))
    screen = screen_tools(shot=shot)
    first = await find(screen, "look_at_screen").handler({"reason": "what is there"})
    shot._error = None
    second = await find(screen, "look_at_screen").handler({"reason": "what is there"})
    assert first["content"][0]["text"] == (
        "The capture failed (boom); look_at_screen again to retry."
    )
    assert second["content"][1]["type"] == "image"
