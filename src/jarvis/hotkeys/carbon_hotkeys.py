import ctypes
from collections.abc import Callable

CARBON = "/System/Library/Frameworks/Carbon.framework/Carbon"
EVENT_CLASS_KEYBOARD = int.from_bytes(b"keyb", "big")
EVENT_HOT_KEY_PRESSED = 5
EVENT_PARAM_DIRECT_OBJECT = int.from_bytes(b"----", "big")
TYPE_EVENT_HOT_KEY_ID = int.from_bytes(b"hkid", "big")
SIGNATURE = int.from_bytes(b"jrvs", "big")
HOT_KEY_EXCLUSIVE = 1
NO_ERR = 0


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class CarbonHotKeys:
    """Registers global hot keys through Carbon `RegisterEventHotKey`; no permission is needed.

    `register` binds a Carbon modifier mask and a virtual key code exclusively and returns the
    OSStatus (0 is `noErr`). The handler `install` sets calls `on_press(index)` with the
    registration's index, on the thread that runs `run`, the Carbon application event loop.
    `release` unregisters every key.
    """

    def __init__(self) -> None:
        carbon = ctypes.CDLL(CARBON)
        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.InstallEventHandler.argtypes = [
            ctypes.c_void_p,
            _HANDLER,
            ctypes.c_uint32,
            ctypes.POINTER(_EventTypeSpec),
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        carbon.InstallEventHandler.restype = ctypes.c_int32
        carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            _EventHotKeyID,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        carbon.RegisterEventHotKey.restype = ctypes.c_int32
        carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        carbon.UnregisterEventHotKey.restype = ctypes.c_int32
        carbon.GetEventParameter.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        carbon.GetEventParameter.restype = ctypes.c_int32
        carbon.RunApplicationEventLoop.argtypes = []
        carbon.RunApplicationEventLoop.restype = None
        self._carbon = carbon
        self._target = carbon.GetApplicationEventTarget()
        self._refs: list[ctypes.c_void_p] = []
        self._handler: _HANDLER | None = None

    def install(self, on_press: Callable[[int], None]) -> int:
        """Installs the hot-key press handler and returns its OSStatus."""

        def handle(_call: int, event: int, _data: int) -> int:
            key = _EventHotKeyID()
            status = self._carbon.GetEventParameter(
                event,
                EVENT_PARAM_DIRECT_OBJECT,
                TYPE_EVENT_HOT_KEY_ID,
                None,
                ctypes.sizeof(key),
                None,
                ctypes.byref(key),
            )
            if status == NO_ERR:
                on_press(key.id)
            return NO_ERR

        self._handler = _HANDLER(handle)
        spec = _EventTypeSpec(EVENT_CLASS_KEYBOARD, EVENT_HOT_KEY_PRESSED)
        return self._carbon.InstallEventHandler(
            self._target, self._handler, 1, ctypes.byref(spec), None, None
        )

    def register(self, index: int, modifiers: int, code: int) -> int:
        """Registers key `code` with `modifiers` as registration `index`; returns the OSStatus."""
        ref = ctypes.c_void_p()
        status = self._carbon.RegisterEventHotKey(
            code,
            modifiers,
            _EventHotKeyID(SIGNATURE, index),
            self._target,
            HOT_KEY_EXCLUSIVE,
            ctypes.byref(ref),
        )
        if status == NO_ERR:
            self._refs.append(ref)
        return status

    def run(self) -> None:
        """Runs the Carbon event loop, which dispatches presses on the calling thread."""
        self._carbon.RunApplicationEventLoop()

    def release(self) -> None:
        """Unregisters every registered key."""
        for ref in self._refs:
            self._carbon.UnregisterEventHotKey(ref)
        self._refs.clear()
