import ctypes
import threading
from collections.abc import Callable

CORE_GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
SESSION_TAP = 1
HEAD_INSERT = 0
LISTEN_ONLY = 1
LEFT_MOUSE_DOWN = 1
RIGHT_MOUSE_DOWN = 3
KEY_DOWN = 10
DISABLED_BY_TIMEOUT = 0xFFFFFFFE
DISABLED_BY_USER_INPUT = 0xFFFFFFFF
KEYCODE_FIELD = 9
USER_DATA_FIELD = 42
COMMAND_FLAG = 1 << 20
V_KEY = 9
OWN_EVENT = int.from_bytes(b"jrvs", "big")
MASK = (1 << KEY_DOWN) | (1 << LEFT_MOUSE_DOWN) | (1 << RIGHT_MOUSE_DOWN)

_CALLBACK = ctypes.CFUNCTYPE(
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p
)


def event_kind(event_type: int, code: int, flags: int, mark: int) -> str | None:
    """Names an input event for Jarvis: `paste`, `typed`, `focus`, or None for the rest.

    A key down with the Command flag on the V key is `paste`, every other key down is `typed`,
    and a left or right mouse down is `focus`. An event Jarvis posted itself carries `OWN_EVENT`
    as its source user data and is None.
    """
    if mark == OWN_EVENT:
        return None
    if event_type == KEY_DOWN:
        return "paste" if code == V_KEY and flags & COMMAND_FLAG else "typed"
    if event_type in (LEFT_MOUSE_DOWN, RIGHT_MOUSE_DOWN):
        return "focus"
    return None


class KeyTap:
    """A listen-only Quartz event tap on the session that reports the owner's keys and clicks.

    `start(on_event)` creates the tap for key downs and left and right mouse downs and runs it on
    a daemon thread's run loop, calling `on_event(kind)` with each event's `event_kind`; the key
    itself stays in the tap. The tap needs Input Monitoring for the app that runs Jarvis, and
    `start` returns whether the tap exists. A tap the system disables for a timeout or for user
    input is enabled again. `granted` returns whether Input Monitoring is granted;
    `request_access` shows the system's Input Monitoring prompt once and returns whether it did;
    `start` on a running tap returns True, and `restart` ends the running tap and creates a new
    one, which receives keys once the grant exists.
    """

    def __init__(self) -> None:
        graphics = ctypes.CDLL(CORE_GRAPHICS)
        graphics.CGEventTapCreate.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint64,
            _CALLBACK,
            ctypes.c_void_p,
        ]
        graphics.CGEventTapCreate.restype = ctypes.c_void_p
        graphics.CGEventTapEnable.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        graphics.CGEventTapEnable.restype = None
        graphics.CGEventGetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        graphics.CGEventGetIntegerValueField.restype = ctypes.c_int64
        graphics.CGEventGetFlags.argtypes = [ctypes.c_void_p]
        graphics.CGEventGetFlags.restype = ctypes.c_uint64
        graphics.CGPreflightListenEventAccess.argtypes = []
        graphics.CGPreflightListenEventAccess.restype = ctypes.c_bool
        graphics.CGRequestListenEventAccess.argtypes = []
        graphics.CGRequestListenEventAccess.restype = ctypes.c_bool
        foundation = ctypes.CDLL(CORE_FOUNDATION)
        foundation.CFMachPortCreateRunLoopSource.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_long,
        ]
        foundation.CFMachPortCreateRunLoopSource.restype = ctypes.c_void_p
        foundation.CFRunLoopGetCurrent.argtypes = []
        foundation.CFRunLoopGetCurrent.restype = ctypes.c_void_p
        foundation.CFRunLoopAddSource.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        foundation.CFRunLoopAddSource.restype = None
        foundation.CFRunLoopStop.argtypes = [ctypes.c_void_p]
        foundation.CFRunLoopStop.restype = None
        foundation.CFRunLoopRun.argtypes = []
        foundation.CFRunLoopRun.restype = None
        self._graphics = graphics
        self._foundation = foundation
        self._mode = ctypes.c_void_p.in_dll(foundation, "kCFRunLoopDefaultMode")
        self._callback: _CALLBACK | None = None
        self._tap: int | None = None
        self._loop: int | None = None

    def start(self, on_event: Callable[[str], None]) -> bool:
        """Creates the tap and runs it on a daemon thread; returns whether the tap exists."""
        if self._tap:
            return True
        graphics = self._graphics

        def handle(_proxy: int, event_type: int, event: int, _info: int) -> int:
            if event_type in (DISABLED_BY_TIMEOUT, DISABLED_BY_USER_INPUT):
                graphics.CGEventTapEnable(self._tap, True)
                return event
            kind = event_kind(
                event_type,
                graphics.CGEventGetIntegerValueField(event, KEYCODE_FIELD),
                graphics.CGEventGetFlags(event),
                graphics.CGEventGetIntegerValueField(event, USER_DATA_FIELD),
            )
            if kind is not None:
                on_event(kind)
            return event

        self._callback = _CALLBACK(handle)
        self._tap = graphics.CGEventTapCreate(
            SESSION_TAP, HEAD_INSERT, LISTEN_ONLY, MASK, self._callback, None
        )
        if not self._tap:
            return False
        threading.Thread(target=self._run, name="key_tap", daemon=True).start()
        return True

    def restart(self, on_event: Callable[[str], None]) -> bool:
        """Ends the running tap and creates a new one; returns whether the tap exists."""
        if self._tap:
            self._graphics.CGEventTapEnable(self._tap, False)
            if self._loop:
                self._foundation.CFRunLoopStop(self._loop)
            self._tap = None
            self._loop = None
        return self.start(on_event)

    def granted(self) -> bool:
        """Returns whether Input Monitoring is granted to the app that runs Jarvis."""
        return bool(self._graphics.CGPreflightListenEventAccess())

    def request_access(self) -> bool:
        """Asks the system for Input Monitoring when it is missing; returns whether it asked."""
        if self.granted():
            return False
        self._graphics.CGRequestListenEventAccess()
        return True

    def _run(self) -> None:
        foundation = self._foundation
        self._loop = foundation.CFRunLoopGetCurrent()
        source = foundation.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        foundation.CFRunLoopAddSource(foundation.CFRunLoopGetCurrent(), source, self._mode)
        self._graphics.CGEventTapEnable(self._tap, True)
        foundation.CFRunLoopRun()
