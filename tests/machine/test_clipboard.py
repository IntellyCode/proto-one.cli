# ruff: noqa: N802

import pytest

from jarvis.machine.macos.clipboard import PLAIN_TEXT, Clipboard


class FakeBoard:
    """A pasteboard that records every call and answers `setString_forType_`."""

    def __init__(self, accepted: bool = True):
        self._accepted = accepted
        self.calls = []

    def clearContents(self):
        """Records the clear."""
        self.calls.append(("clearContents",))

    def setString_forType_(self, text: str, kind: str) -> bool:
        """Records the write and answers with the configured outcome."""
        self.calls.append(("setString_forType_", text, kind))
        return self._accepted


def test_put_clears_and_writes_the_text_as_plain_text():
    board = FakeBoard()
    Clipboard(board).put("Grüße 🙂\nline two")
    assert board.calls == [
        ("clearContents",),
        ("setString_forType_", "Grüße 🙂\nline two", PLAIN_TEXT),
    ]


def test_a_refused_text_raises():
    board = FakeBoard(accepted=False)
    with pytest.raises(RuntimeError) as error:
        Clipboard(board).put("Grüße")
    assert str(error.value) == "The clipboard refused the text."
