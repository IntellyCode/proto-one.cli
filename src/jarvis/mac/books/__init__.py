"""Apple Books: the library, a book's contents and text, highlights and notes."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "Books"
BUNDLE = "com.apple.iBooksX"


def _tools(context: MacContext) -> list[Tool]:
    import Foundation
    import Quartz

    from jarvis.mac.books.book_file import BookFile
    from jarvis.mac.books.book_notes import ANNOTATION_DIR, BookNotes
    from jarvis.mac.books.books_library import LIBRARY_DIR, BooksLibrary
    from jarvis.mac.books.books_tools import BooksTools

    return BooksTools(
        BooksLibrary(LIBRARY_DIR),
        BookNotes(ANNOTATION_DIR),
        BookFile(Foundation),
        Quartz,
        context.readable,
    ).tools()


_LINE = (
    "Apple Books: search the library, read the contents, the text and the highlights and "
    "notes of a book."
)
BOOKS = App(
    switch="books",
    line=_LINE,
    look_line=_LINE,
    tools=_tools,
    automation=(NAME,),
    windows={NAME: BUNDLE},
)
