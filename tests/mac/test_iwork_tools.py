import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from jarvis.mac.iwork_documents import CLOSE, ID, MAKE, OPEN, SEND, IWorkDocuments
from jarvis.mac.iwork_tools import IWorkTools
from jarvis.mac.keynote_document import KeynoteDocument
from jarvis.mac.numbers_document import NumbersDocument
from jarvis.mac.pages_document import READ, PagesDocument
from jarvis.sdk.read_check import ReadCheck
from tests.mac.iwork_fakes import FakeApp, FakeFoundation, FakeKeeper


class Harness:
    """The iWork tools over fake apps, with the real read and write rules of `home`.

    The task reads all of `home` and writes inside `home/work`. Staged actions land in `staged`.
    """

    def __init__(self, home: Path, replies: dict[str, str] | None = None, guard: int = 1000):
        (home / "work").mkdir(parents=True)
        self.work = home / "work"
        replies = {OPEN: "opened", MAKE: "new", ID: "new", **(replies or {})}
        self.pages = FakeApp("Pages", replies=replies)
        self.foundation = FakeFoundation()
        self.staged: list[tuple[str, Callable[[], Awaitable[str]]]] = []
        check = ReadCheck([home], [], home, [self.work])
        documents = IWorkDocuments(
            {
                ".pages": self.pages,
                ".key": FakeApp("Keynote"),
                ".numbers": FakeApp("Numbers"),
            },
            FakeKeeper(),
            self.foundation,
            poll_s=0.0,
            timeout_s=1.0,
        )
        tools = IWorkTools(
            documents,
            PagesDocument(self.pages),
            KeynoteDocument(FakeApp("Keynote")),
            NumbersDocument(FakeApp("Numbers")),
            self.stage,
            "Denis",
            check.reason,
            check.write_reason,
            guard,
        )
        self.tools = {definition.name: definition.handler for definition in tools.tools()}

    def stage(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Records the staged action and returns its id."""
        self.staged.append((readback, run))
        return "A-1"

    async def call(self, name: str, **args: Any) -> str:
        """Runs one tool and returns its reply text."""
        return (await self.tools[name](args))["content"][0]["text"]


async def test_an_edit_outside_the_write_folders_answers_the_policy_and_runs_nothing(tmp_path):
    harness = Harness(tmp_path)
    reply = await harness.call(
        "pages_edit", path=str(tmp_path / "a.pages"), op="append", text="x"
    )
    assert "outside the folders this task may write" in reply
    assert harness.pages.calls == []


async def test_export_and_save_as_write_only_inside_the_write_folders(tmp_path):
    harness = Harness(tmp_path)
    source = str(harness.work / "a.pages")
    exported = await harness.call(
        "iwork_export", path=source, to=str(tmp_path / "a.pdf"), format="PDF"
    )
    saved = await harness.call("iwork_save", path=source, save_as=str(tmp_path / "b.pages"))
    assert "may write" in exported and "may write" in saved
    assert harness.pages.calls == []


async def test_create_takes_a_free_name_inside_the_write_folders(tmp_path):
    harness = Harness(tmp_path)
    taken = harness.work / "taken.pages"
    taken.write_text("x")
    assert "already exists" in await harness.call("iwork_create", path=str(taken))
    reply = await harness.call("iwork_create", path=str(harness.work / "new.pages"))
    assert reply.startswith("Created new.pages at")


async def test_delete_stages_a_readback_and_trashes_only_when_run(tmp_path):
    harness = Harness(tmp_path)
    doc = harness.work / "old.pages"
    doc.write_text("x")
    reply = await harness.call("iwork_delete", path=str(doc))
    assert reply.startswith("Staged as A-1.")
    readback, run = harness.staged[0]
    assert readback.startswith(f"Move the Pages document old.pages in {harness.work}, last changed")
    assert harness.foundation.manager.trashed == []
    await run()
    assert harness.foundation.manager.trashed == [str(doc)]


async def test_close_leaves_the_owners_documents_open_and_saves_the_tasks(tmp_path):
    harness = Harness(tmp_path)
    mine = str(harness.work / "mine.pages")
    owners = await harness.call("iwork_close", path=str(tmp_path / "his.pages"))
    assert "stays open" in owners
    await harness.call("iwork_create", path=mine)
    assert await harness.call("iwork_close", path=mine) == f"Closed {mine}."
    assert (SEND, ("new", "close", "")) in harness.pages.calls


async def test_a_long_read_ends_with_the_offset_that_continues_it(tmp_path):
    reply = '{"sections": ["abcdefghij"], "placeholders": []}'
    harness = Harness(tmp_path, replies={READ: reply}, guard=4)
    path = str(tmp_path / "a.pages")
    first = await harness.call("iwork_read", path=path)
    rest = await harness.call("iwork_read", path=path, offset=8)
    assert first == "abcd\n[The text continues at offset 4 of 10.]"
    assert rest == "ij"


async def test_a_read_closes_only_the_document_it_opened(tmp_path):
    reply = '{"sections": ["text"], "placeholders": []}'
    fresh = Harness(tmp_path / "fresh", replies={READ: reply})
    held = Harness(tmp_path / "held", replies={READ: reply, OPEN: "open"})
    path = os.path.realpath(tmp_path / "fresh" / "a.pages")
    await fresh.call("iwork_read", path=path)
    await held.call("iwork_read", path=str(tmp_path / "held" / "a.pages"))
    assert fresh.pages.calls[-1] == (CLOSE, (path, "unmodified"))
    assert CLOSE not in [script for script, _ in held.pages.calls]


async def test_a_symlinked_decomposed_path_reaches_the_app_as_its_real_nfc_path(tmp_path):
    harness = Harness(tmp_path)
    (tmp_path / "link").symlink_to(harness.work)
    await harness.call("iwork_create", path=str(tmp_path / "link" / "Café.pages"))
    expected = os.path.realpath(harness.work / "Café.pages")
    assert (SEND, ("new", "save_in", expected)) in harness.pages.calls
