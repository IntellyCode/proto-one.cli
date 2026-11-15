from typing import Any

from loguru import logger

PLAIN_TEXT = "public.utf8-plain-text"


class Clipboard:
    """Puts text on the general pasteboard as plain text, replacing what it held.

    `board` is the `NSPasteboard` the text goes to.
    """

    def __init__(self, board: Any):
        self._board = board

    def put(self, text: str):
        """Replaces the pasteboard's contents with `text` as plain text."""
        self._board.clearContents()
        if not self._board.setString_forType_(text, PLAIN_TEXT):
            raise RuntimeError("The clipboard refused the text.")
        logger.info("Clipboard holds {} characters", len(text))
