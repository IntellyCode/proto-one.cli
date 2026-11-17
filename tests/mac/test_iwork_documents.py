import json

import pytest

from jarvis.mac.iwork_documents import (
    CLOSE,
    DISCARD,
    ID,
    LIST,
    MAKE,
    OPEN,
    PASSWORD,
    SEND,
    STATE,
    IWorkDocuments,
)
from tests.mac.iwork_fakes import FakeApp, FakeFoundation, FakeKeeper


class FakeClock:
    """Stand-in for the monotonic clock that advances one second on every read."""

    def __init__(self):
        self._now = 0.0

    def __call__(self) -> float:
        """Returns the current time and moves the clock on."""
        self._now += 1.0
        return self._now


def documents(
    pages: FakeApp, keynote: FakeApp | None = None, foundation: FakeFoundation | None = None
) -> IWorkDocuments:
    """Builds `IWorkDocuments` over the fakes with a three-second confirmation window."""
    return IWorkDocuments(
        {
            ".pages": pages,
            ".key": keynote or FakeApp("Keynote", running=False),
            ".numbers": FakeApp("Numbers", running=False),
        },
        FakeKeeper(),
        foundation or FakeFoundation(),
        poll_s=0.0,
        timeout_s=3.0,
        clock=FakeClock(),
    )


async def test_the_listing_asks_only_running_apps():
    keynote = FakeApp("Keynote", running=False)
    open_doc = {"name": "a", "path": "/w/a.pages", "modified": False}
    pages = FakeApp("Pages", replies={LIST: json.dumps([open_doc])})
    found = await documents(pages, keynote).documents()
    assert found == [{"app": "Pages", **open_doc}]
    assert keynote.calls == []


async def test_create_sends_the_save_and_waits_for_the_document_to_show_it():
    pages = FakeApp("Pages", replies={MAKE: "D1", STATE: "false\t/w/b.pages"})
    docs = documents(pages)
    assert await docs.create("/w/b.pages", "Blank") == "b.pages"
    assert pages.calls == [
        (MAKE, ("Blank", "templates", "documentTemplate")),
        (SEND, ("D1", "save_in", "/w/b.pages")),
        (STATE, ("D1",)),
    ]
    assert docs.opened("/w/b.pages")


async def test_a_save_the_document_never_shows_raises_a_timeout():
    pages = FakeApp("Pages", replies={ID: "D1", STATE: "true\t/w/a.pages"})
    with pytest.raises(TimeoutError, match="unconfirmed after 3 s"):
        await documents(pages).save("/w/a.pages", "")


async def test_the_instance_closes_with_saving_through_the_send_and_forgets_the_path():
    pages = FakeApp("Pages", replies={OPEN: "opened", ID: "D1", STATE: "gone"})
    docs = documents(pages)
    await docs.open("/w/a.pages")
    assert docs.opened("/w/a.pages")
    await docs.close("/w/a.pages", "yes")
    assert (SEND, ("D1", "close", "")) in pages.calls
    assert not docs.opened("/w/a.pages")
    await docs.close("/w/c.pages", "unmodified")
    assert pages.calls[-1] == (CLOSE, ("/w/c.pages", "unmodified"))


async def test_an_open_document_stays_unremembered():
    docs = documents(FakeApp("Pages", replies={OPEN: "open"}))
    await docs.open("/w/a.pages")
    assert not docs.opened("/w/a.pages")


async def test_save_as_moves_the_remembered_path():
    pages = FakeApp("Pages", replies={OPEN: "opened", ID: "D1", STATE: "false\t/w/c.pages"})
    docs = documents(pages)
    await docs.open("/w/a.pages")
    await docs.save("/w/a.pages", "/w/c.pages")
    assert (SEND, ("D1", "save_in", "/w/c.pages")) in pages.calls
    assert docs.opened("/w/c.pages") and not docs.opened("/w/a.pages")


async def test_trash_closes_the_open_document_and_moves_the_file():
    pages = FakeApp("Pages")
    foundation = FakeFoundation()
    line = await documents(pages, foundation=foundation).trash("/w/a.pages")
    assert pages.calls == [(DISCARD, ("/w/a.pages",))]
    assert foundation.manager.trashed == ["/w/a.pages"]
    assert line == "Moved /w/a.pages to the Trash."


async def test_a_refused_trash_answers_the_reason():
    docs = documents(FakeApp("Pages", running=False), foundation=FakeFoundation(moves=False))
    with pytest.raises(RuntimeError, match="holds no Trash"):
        await docs.trash("/w/a.pages")


def test_another_file_type_answers_the_endings():
    with pytest.raises(ValueError, match=".pages, .key and .numbers"):
        documents(FakeApp("Pages")).app("/w/a.docx")


async def test_password_removal_runs_the_script_and_saves():
    pages = FakeApp("Pages", replies={ID: "D1", STATE: "false\t/w/a.pages"})
    line = await documents(pages).password("/w/a.pages", "tulip", "", True)
    assert pages.calls[0] == (PASSWORD, ("/w/a.pages", "remove", "tulip", ""))
    assert (SEND, ("D1", "save", "/w/a.pages")) in pages.calls
    assert line == "Removed the password from /w/a.pages."
