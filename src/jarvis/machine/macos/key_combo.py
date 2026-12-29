from typing import Self

from pydantic import BaseModel, ConfigDict

from jarvis.config.key_combination import KeyCombination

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
    """A `KeyCombination` as Carbon takes it: modifier flags and a virtual key code."""

    model_config = ConfigDict(frozen=True)

    modifiers: int
    code: int

    @classmethod
    def parse(cls, text: str) -> Self:
        """Parses `text` into flags and a code; an unknown name raises `ValueError`."""
        combination = KeyCombination.parse(text)
        flags = sum(MODIFIERS[name] for name in combination.modifiers)
        return cls(modifiers=flags, code=KEY_CODES[combination.key])
