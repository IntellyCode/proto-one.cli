from collections.abc import Callable

KEY_M = 46
FALLBACK = ["m", "M"]


class LayoutKeys:
    """Names the characters a physical key types across the enabled keyboard layouts.

    `characters(code)` returns each distinct single letter that key code types with and without
    Shift in any layout, in layout order; `fallback` is `["m", "M"]` for the M key when the
    translation yields nothing. A terminal reports characters, so a binding on those characters
    fires from the physical key under every layout.
    """

    def __init__(self, translate: Callable[[int, bool], list[str]]) -> None:
        self._translate = translate

    def characters(self, code: int) -> list[str]:
        """Returns the letters key `code` types in the enabled layouts."""
        found = [*self._translate(code, False), *self._translate(code, True)]
        letters = list(dict.fromkeys(text for text in found if len(text) == 1 and text.isalpha()))
        return letters or FALLBACK
