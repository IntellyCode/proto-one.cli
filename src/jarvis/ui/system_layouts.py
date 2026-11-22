import ctypes

CARBON = "/System/Library/Frameworks/Carbon.framework/Carbon"
CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
APPLICATION_SERVICES = (
    "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
)
KEY_ACTION_DOWN = 0
SHIFT_STATE = 2
NO_DEAD_KEYS = 1
MAX_CHARS = 4


class SystemLayouts:
    """Translates a virtual key code through the enabled keyboard layouts of this Mac.

    `translate(code, shift)` returns, per enabled keyboard layout, the characters that key types
    with or without Shift (Text Input Sources and `UCKeyTranslate`); input sources without layout
    data contribute nothing.
    """

    def __init__(self) -> None:
        carbon = ctypes.CDLL(CARBON)
        core = ctypes.CDLL(CORE_FOUNDATION)
        services = ctypes.CDLL(APPLICATION_SERVICES)
        carbon.TISCreateInputSourceList.restype = ctypes.c_void_p
        carbon.TISCreateInputSourceList.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        carbon.TISGetInputSourceProperty.restype = ctypes.c_void_p
        carbon.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        carbon.UCKeyTranslate.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint16,
            ctypes.c_uint16,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_uint16),
        ]
        carbon.UCKeyTranslate.restype = ctypes.c_int32
        core.CFArrayGetCount.restype = ctypes.c_long
        core.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        core.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        core.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        core.CFDataGetBytePtr.restype = ctypes.c_void_p
        core.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
        core.CFRelease.argtypes = [ctypes.c_void_p]
        services.CGEventSourceGetKeyboardType.restype = ctypes.c_uint32
        services.CGEventSourceGetKeyboardType.argtypes = [ctypes.c_int32]
        self._carbon = carbon
        self._core = core
        self._property = ctypes.c_void_p.in_dll(carbon, "kTISPropertyUnicodeKeyLayoutData")
        self._keyboard_type = services.CGEventSourceGetKeyboardType(0)

    def translate(self, code: int, shift: bool) -> list[str]:
        """Returns the characters key `code` types in each enabled layout."""
        sources = self._carbon.TISCreateInputSourceList(None, False)
        try:
            characters = []
            for index in range(self._core.CFArrayGetCount(sources)):
                source = self._core.CFArrayGetValueAtIndex(sources, index)
                data = self._carbon.TISGetInputSourceProperty(source, self._property)
                if data:
                    layout = self._core.CFDataGetBytePtr(data)
                    characters.append(self._key(layout, code, shift))
            return [text for text in characters if text]
        finally:
            self._core.CFRelease(sources)

    def _key(self, layout: int, code: int, shift: bool) -> str:
        dead = ctypes.c_uint32(0)
        length = ctypes.c_ulong(0)
        buffer = (ctypes.c_uint16 * MAX_CHARS)()
        status = self._carbon.UCKeyTranslate(
            layout,
            code,
            KEY_ACTION_DOWN,
            SHIFT_STATE if shift else 0,
            self._keyboard_type,
            NO_DEAD_KEYS,
            ctypes.byref(dead),
            MAX_CHARS,
            ctypes.byref(length),
            buffer,
        )
        if status != 0:
            return ""
        return "".join(chr(unit) for unit in buffer[: length.value])
