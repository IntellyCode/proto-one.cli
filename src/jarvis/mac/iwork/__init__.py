"""Pages, Keynote and Numbers: documents named by their paths, read and edited."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAMES = ("Pages", "Keynote", "Numbers")
BUNDLES = {name: f"com.apple.iWork.{name}" for name in NAMES}


def _tools(context: MacContext) -> list[Tool]:
    import Foundation

    from jarvis.mac.iwork.iwork_app import IWorkApp
    from jarvis.mac.iwork.iwork_content import IWorkContent
    from jarvis.mac.iwork.iwork_documents import IWorkDocuments
    from jarvis.mac.iwork.iwork_tools import IWorkTools
    from jarvis.mac.iwork.keynote_document import KeynoteDocument
    from jarvis.mac.iwork.numbers_document import NumbersDocument
    from jarvis.mac.iwork.pages_document import PagesDocument

    pages, keynote, numbers = (IWorkApp(context.app(name, BUNDLES[name])) for name in NAMES)
    documents = IWorkDocuments({".pages": pages, ".key": keynote, ".numbers": numbers}, Foundation)
    return IWorkTools(
        documents,
        PagesDocument(pages),
        KeynoteDocument(keynote),
        NumbersDocument(numbers),
        IWorkContent(),
        context.owner,
        context.readable,
        context.writable,
    ).tools()


IWORK = App(
    switch="iwork",
    line="Pages, Keynote and Numbers: list, read, create, save, export, close and delete "
    "documents.",
    look_line="Pages, Keynote and Numbers: list and read documents.",
    tools=_tools,
    automation=NAMES,
    windows=BUNDLES,
)
