from jarvis.mac.screen_tools import ScreenTools
from jarvis.mac.window_info import WindowInfo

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
    """Stand-in for `TextTyper` that records each put and returns the configured sentence."""

    def __init__(self, line: str = "Typed 17 characters into Mail."):
        self._line = line
        self.calls: list[tuple[str, str | None]] = []
        self.copies: list[str] = []

    async def put(self, text: str, app: str | None) -> str:
        """Records the call and returns the configured sentence."""
        self.calls.append((text, app))
        return self._line

    async def put_front(self, text: str) -> str:
        """Records the call with no app and returns the configured sentence."""
        self.calls.append((text, None))
        return self._line

    async def copy(self, text: str):
        """Records the text of the copy."""
        self.copies.append(text)


AWAY = "the latest words in that conversation came from another voice"


def screen_tools(
    windows: FakeWindows | None = None,
    shot: FakeShot | None = None,
    typer: FakeTyper | None = None,
    owner: bool = True,
    reason: str = AWAY,
) -> ScreenTools:
    async def absence() -> str:
        return "" if owner else reason

    return ScreenTools(
        windows or FakeWindows(),
        shot or FakeShot(),
        typer or FakeTyper(),
        absence,
        "Alex",
    )


def find(screen: ScreenTools, name: str):
    return next(definition for definition in screen.tools() if definition.name == name)


def refusal(reason: str = AWAY) -> str:
    return (
        "Alex's screen opens on his own words while he is present in the conversation of this "
        f"task, and {reason}; say so in your report."
    )


async def test_look_at_screen_shows_the_caption_and_the_capture():
    shot = FakeShot()
    screen = screen_tools(shot=shot)
    window = await find(screen, "look_at_screen").handler({})
    display = await find(screen, "look_at_screen").handler({"scope": "screen"})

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


async def test_type_text_writes_at_the_caret_and_returns_the_typer_sentence():
    typer = FakeTyper()
    screen = screen_tools(typer=typer)
    result = await find(screen, "type_text").handler(
        {"text": "Yes, Thursday works.", "app": "Mail"}
    )

    assert typer.calls == [("Yes, Thursday works.", "Mail")]
    assert result["content"][0]["text"] == "Typed 17 characters into Mail."
    assert "app" in find(screen, "type_text").input_schema["required"]


async def test_copy_text_fills_the_clipboard_and_counts_the_characters():
    typer = FakeTyper()
    await find(screen_tools(typer=typer), "copy_text").handler({"text": "hello"})

    assert typer.copies == ["hello"]


async def test_look_at_screen_refuses_while_he_is_absent():
    windows = FakeWindows()
    shot = FakeShot()
    screen = screen_tools(windows, shot, owner=False)
    looked = await find(screen, "look_at_screen").handler({})

    assert looked["content"][0]["text"] == refusal()
    assert (windows.calls, shot.calls) == (0, [])


async def test_type_text_refuses_while_he_is_absent():
    typer = FakeTyper()
    screen = screen_tools(typer=typer, owner=False)
    typed = await find(screen, "type_text").handler({"text": "Hello.", "app": "Mail"})

    assert typed["content"][0]["text"] == refusal()
    assert typer.calls == []


async def test_copy_text_refuses_while_he_is_absent():
    typer = FakeTyper()
    screen = screen_tools(typer=typer, owner=False)
    copied = await find(screen, "copy_text").handler({"text": "hello"})

    assert copied["content"][0]["text"] == refusal()
    assert typer.copies == []


async def test_quick_tools_hold_type_text_and_copy_text_and_skip_the_presence_check():
    typer = FakeTyper()
    paste, copy = screen_tools(typer=typer, owner=False).quick_tools()
    pasted = await paste.handler({"text": "Dear Anna,"})
    await copy.handler({"text": "hello"})

    assert (paste.name, copy.name) == ("type_text", "copy_text")
    assert paste.input_schema["required"] == ["text"]
    assert typer.calls == [("Dear Anna,", None)]
    assert pasted["content"][0]["text"] == "Typed 17 characters into Mail."
    assert typer.copies == ["hello"]


def test_both_text_schemas_take_at_least_one_character():
    screen = screen_tools()
    for name in ("type_text", "copy_text"):
        assert find(screen, name).input_schema["properties"]["text"]["minLength"] == 1


async def test_a_failed_capture_leaves_the_view_empty():
    screen = screen_tools(shot=FakeShot(error=RuntimeError("could not create image from window")))
    assert await screen.view() == []


async def test_a_failed_window_look_answers_the_error_line_and_the_tool_stays_usable():
    shot = FakeShot(error=RuntimeError("The capture failed (boom); look_at_screen again to retry."))
    screen = screen_tools(shot=shot)
    first = await find(screen, "look_at_screen").handler({})
    shot._error = None
    second = await find(screen, "look_at_screen").handler({})
    assert first["content"][0]["text"] == (
        "The capture failed (boom); look_at_screen again to retry."
    )
    assert second["content"][1]["type"] == "image"
