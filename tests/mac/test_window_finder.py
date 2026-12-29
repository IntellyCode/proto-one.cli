from types import SimpleNamespace

from jarvis.mac.screen.window_finder import WindowFinder


class FakeKeeper:
    """Stand-in for `FocusKeeper` that answers `front()` with a fixed value and counts calls."""

    def __init__(self, front: tuple[int, str] | None):
        self._front = front
        self.calls = 0

    async def front(self) -> tuple[int, str] | None:
        """Records the call and returns the scripted front process."""
        self.calls += 1
        return self._front


def fake_quartz(windows: list[dict]) -> SimpleNamespace:
    """Builds a fake Quartz module over `windows` that records each window-list call."""
    calls = []

    def window_list(option: int, relative_to: int) -> list[dict]:
        calls.append((option, relative_to))
        return windows

    return SimpleNamespace(
        kCGWindowOwnerPID="kCGWindowOwnerPID",
        kCGWindowLayer="kCGWindowLayer",
        kCGWindowBounds="kCGWindowBounds",
        kCGWindowOwnerName="kCGWindowOwnerName",
        kCGWindowName="kCGWindowName",
        kCGWindowNumber="kCGWindowNumber",
        kCGWindowSharingState="kCGWindowSharingState",
        kCGWindowIsOnscreen="kCGWindowIsOnscreen",
        kCGWindowListOptionOnScreenOnly=1,
        kCGWindowListExcludeDesktopElements=16,
        kCGNullWindowID=0,
        CGWindowListCopyWindowInfo=window_list,
        calls=calls,
    )


def window(
    pid: int = 501,
    layer: int = 0,
    number: int = 12,
    name: str | None = "Re: Budget",
    app: str = "Mail",
    bounds: tuple[float, float, float, float] = (10.0, 20.0, 800.0, 600.0),
    sharing: int = 1,
) -> dict:
    """Builds one window-list entry as Quartz reports it."""
    entry = {
        "kCGWindowOwnerPID": pid,
        "kCGWindowLayer": layer,
        "kCGWindowNumber": number,
        "kCGWindowSharingState": sharing,
        "kCGWindowOwnerName": app,
        "kCGWindowBounds": {
            "X": bounds[0],
            "Y": bounds[1],
            "Width": bounds[2],
            "Height": bounds[3],
        },
    }
    if name is not None:
        entry["kCGWindowName"] = name
    return entry


async def test_the_front_window_of_the_front_pid_comes_back():
    quartz = fake_quartz([window(number=12, name="Re: Budget")])
    finder = WindowFinder(FakeKeeper((501, "com.apple.mail")), quartz)
    info = await finder.front()
    assert info is not None
    assert info.app == "Mail"
    assert info.bundle_id == "com.apple.mail"
    assert info.pid == 501
    assert info.title == "Re: Budget"
    assert info.window_id == 12
    assert info.bounds == (10.0, 20.0, 800.0, 600.0)


async def test_a_floating_panel_and_another_pid_are_skipped():
    quartz = fake_quartz(
        [
            window(pid=900, number=3),
            window(layer=25, number=4),
            window(number=12),
        ]
    )
    finder = WindowFinder(FakeKeeper((501, "com.apple.mail")), quartz)
    info = await finder.front()
    assert info is not None
    assert info.window_id == 12


async def test_an_app_with_no_window_answers_the_bundle_id_and_no_number():
    quartz = fake_quartz([window(pid=900)])
    finder = WindowFinder(FakeKeeper((501, "com.apple.mail")), quartz)
    info = await finder.front()
    assert info is not None
    assert info.app == "com.apple.mail"
    assert info.bundle_id == "com.apple.mail"
    assert info.pid == 501
    assert info.window_id is None
    assert info.bounds is None


async def test_an_unknown_front_process_reads_none_without_the_window_list():
    quartz = fake_quartz([window()])
    keeper = FakeKeeper(None)
    finder = WindowFinder(keeper, quartz)
    assert await finder.front() is None
    assert keeper.calls == 1
    assert quartz.calls == []


async def test_the_window_carries_its_layer_sharing_state_and_on_screen_flag():
    entry = window(number=11, sharing=0) | {"kCGWindowIsOnscreen": True}
    finder = WindowFinder(FakeKeeper((501, "com.apple.mail")), fake_quartz([entry]))
    info = await finder.front()
    assert info is not None
    assert (info.window_id, info.layer, info.sharing, info.on_screen) == (11, 0, 0, True)
