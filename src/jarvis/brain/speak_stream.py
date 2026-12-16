import re
from typing import Any

TEXT_KEY = re.compile(r'"text"\s*:\s*"')
ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
HIGH = range(0xD800, 0xDC00)
LOW = range(0xDC00, 0xE000)


class SpeakStream:
    r"""The `text` string of one `speak` call, decoded as its JSON input streams in.

    `feed()` takes the next fragment of the input and returns the characters of `text` it
    completes: escape sequences, `\\u` sequences and surrogate pairs decode once whole, and
    trailing whitespace is held until a later character follows it, so the text a call ends on
    carries no trailing whitespace. `closed` reads whether the string has ended and `written` the
    characters decoded so far. `finish()`
    returns the characters the fragments left and the call's whole text from its complete input.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._start: int | None = None
        self._at = 0
        self._text = ""
        self._closed = False
        self._emitted = 0

    @property
    def closed(self) -> bool:
        """Returns whether the closing quote of `text` has arrived."""
        return self._closed

    @property
    def written(self) -> str:
        """Returns the decoded characters of `text` that have arrived."""
        return self._text

    def feed(self, partial_json: str) -> str:
        """Returns the newly decoded characters of `text` after the fragment `partial_json`."""
        self._buffer += partial_json
        if self._start is None:
            found = TEXT_KEY.search(self._buffer)
            if found is None:
                return ""
            self._start = self._at = found.end()
        while not self._closed and self._at < len(self._buffer):
            char = self._buffer[self._at]
            if char == '"':
                self._closed = True
            elif char != "\\":
                self._text += char
                self._at += 1
            elif not self._escape():
                break
        return self._release()

    def finish(self, args: dict[str, Any]) -> tuple[str, str]:
        """Returns the characters not yet released and the whole `text` of the call's input.

        A call without `text` returns two empty strings.
        """
        text = str(args.get("text", ""))
        return text.rstrip()[self._emitted :], text

    def _release(self) -> str:
        ready = self._text.rstrip()
        released = ready[self._emitted :]
        self._emitted = len(ready)
        return released

    def _escape(self) -> bool:
        """Decodes the escape sequence at `_at`; returns False while the sequence is incomplete."""
        kind = self._buffer[self._at + 1 : self._at + 2]
        if not kind:
            return False
        if kind in ESCAPES:
            self._text += ESCAPES[kind]
            self._at += 2
            return True
        if kind != "u":
            raise ValueError(f"Invalid escape \\{kind} in a speak call's text")
        unit = self._unit(self._at + 2)
        if unit is None:
            return False
        if unit in HIGH:
            following = self._buffer[self._at + 6 : self._at + 8]
            if len(following) < 2 and "\\u".startswith(following):
                return False
            low = self._unit(self._at + 8) if following == "\\u" else None
            if following == "\\u" and low is None:
                return False
            if low is not None and low in LOW:
                self._text += chr(0x10000 + ((unit - 0xD800) << 10) + (low - 0xDC00))
                self._at += 12
                return True
        self._text += chr(unit)
        self._at += 6
        return True

    def _unit(self, at: int) -> int | None:
        """Returns the code unit of four hex digits at `at`, or None while they are incomplete."""
        digits = self._buffer[at : at + 4]
        return int(digits, 16) if len(digits) == 4 else None
