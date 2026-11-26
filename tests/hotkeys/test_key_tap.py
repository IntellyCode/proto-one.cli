from jarvis.hotkeys.key_tap import (
    COMMAND_FLAG,
    KEY_DOWN,
    LEFT_MOUSE_DOWN,
    OWN_EVENT,
    RIGHT_MOUSE_DOWN,
    V_KEY,
    KeyTap,
    event_kind,
)

FLAGS_CHANGED = 12


def test_command_v_is_a_paste_and_every_other_key_down_is_typing():
    assert event_kind(KEY_DOWN, V_KEY, COMMAND_FLAG, 0) == "paste"
    assert event_kind(KEY_DOWN, V_KEY, 0, 0) == "typed"
    assert event_kind(KEY_DOWN, 51, 0, 0) == "typed"
    assert event_kind(KEY_DOWN, 6, COMMAND_FLAG, 0) == "typed"


def test_a_mouse_down_is_a_focus_and_other_events_are_nothing():
    assert event_kind(LEFT_MOUSE_DOWN, 0, 0, 0) == "focus"
    assert event_kind(RIGHT_MOUSE_DOWN, 0, 0, 0) == "focus"
    assert event_kind(FLAGS_CHANGED, 55, COMMAND_FLAG, 0) is None


def test_an_event_jarvis_posted_is_nothing():
    assert event_kind(KEY_DOWN, V_KEY, COMMAND_FLAG, OWN_EVENT) is None
    assert event_kind(KEY_DOWN, 51, 0, OWN_EVENT) is None


class FakeGraphics:
    """Answers the preflight and counts the requests."""

    def __init__(self, granted: bool):
        self.granted = granted
        self.requests = 0

    def CGPreflightListenEventAccess(self) -> bool:  # noqa: N802
        """Returns whether Input Monitoring is granted."""
        return self.granted

    def CGRequestListenEventAccess(self) -> bool:  # noqa: N802
        """Counts the request."""
        self.requests += 1
        return False


def test_access_is_requested_only_when_it_is_missing():
    tap = KeyTap()
    tap._graphics = FakeGraphics(False)
    assert tap.request_access() is True and tap._graphics.requests == 1
    tap._graphics = FakeGraphics(True)
    assert tap.request_access() is False and tap._graphics.requests == 0
