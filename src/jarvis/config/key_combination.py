from string import ascii_lowercase, digits
from typing import Self

from pydantic import BaseModel, ConfigDict

MODIFIER_NAMES = frozenset({"cmd", "shift", "option", "ctrl"})
KEY_NAMES = frozenset({*ascii_lowercase, *digits, "space", "grave"})


class KeyCombination(BaseModel):
    """A global key combination by name, such as `"ctrl+cmd+m"`.

    Modifiers `cmd`, `shift`, `option` and `ctrl`, then one key from letters, digits, `space` and
    `grave`. A key names a physical position, so a combination fires on every input source;
    `grave` is the key left of the first letter of the bottom row on an ISO keyboard and the key
    left of `1` on an ANSI one.
    """

    model_config = ConfigDict(frozen=True)

    modifiers: frozenset[str]
    key: str

    @classmethod
    def parse(cls, text: str) -> Self:
        """Parses `text`; an unknown name raises `ValueError`."""
        *names, key = [part.strip().lower() for part in text.split("+")]
        if not names or key not in KEY_NAMES or not set(names) <= MODIFIER_NAMES:
            raise ValueError(f"Unknown key combination {text!r}")
        return cls(modifiers=frozenset(names), key=key)
