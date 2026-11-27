from typing import Self

from pydantic import BaseModel, ConfigDict

MODIFIERS = {"cmd": 0x100, "shift": 0x200, "option": 0x800, "ctrl": 0x1000}
KEY_CODES = {
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "y": 16,
    "t": 17,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "9": 25,
    "7": 26,
    "8": 28,
    "0": 29,
    "o": 31,
    "u": 32,
    "i": 34,
    "p": 35,
    "l": 37,
    "j": 38,
    "k": 40,
    "n": 45,
    "m": 46,
    "space": 49,
    "grave": 50,
}


class KeyCombo(BaseModel):
    """A global key combination: Carbon modifier flags and a virtual key code.

    `parse` reads `"ctrl+cmd+m"`: modifier names `cmd`, `shift`, `option` and `ctrl`, then one key
    from letters, digits, `space` and `grave`. The code names a physical key position on the
    Apple keyboard, so the combination fires on every input source. `grave` is the key left of the
    first letter of the bottom row on an ISO keyboard and the key left of `1` on an ANSI one.
    """

    model_config = ConfigDict(frozen=True)

    modifiers: int
    code: int

    @classmethod
    def parse(cls, text: str) -> Self:
        """Parses `text` into flags and a code; an unknown name raises `ValueError`."""
        *names, key = [part.strip().lower() for part in text.split("+")]
        if not names or key not in KEY_CODES or any(name not in MODIFIERS for name in names):
            raise ValueError(f"Unknown key combination {text!r}")
        return cls(modifiers=sum(MODIFIERS[name] for name in set(names)), code=KEY_CODES[key])
