import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.mac.iwork_content import EDIT, IWorkContent
from jarvis.mac.iwork_documents import CLOSE, EXPORT, ID, MAKE, OPEN, PASSWORD, SEND, IWorkDocuments
from jarvis.mac.iwork_tools import IWorkTools
from jarvis.mac.keynote_document import EDIT as KEYNOTE_EDIT
from jarvis.mac.keynote_document import KeynoteDocument
from jarvis.mac.numbers_document import NumbersDocument
from jarvis.mac.pages_document import READ, PagesDocument
from jarvis.sdk.read_check import ReadCheck
from jarvis.sdk.tool_call import ToolCall
from jarvis.workers.step_line import StepLine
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
        self.numbers = FakeApp("Numbers", replies={OPEN: "opened"})
        self.keynote = FakeApp("Keynote", replies={OPEN: "opened", KEYNOTE_EDIT: "1\t2\ttrue"})
        self.task = "T-1"
        self.foundation = FakeFoundation()
        self.staged: list[tuple[str, Callable[[], Awaitable[str]]]] = []
        check = ReadCheck([home], [], home, [self.work])
        documents = IWorkDocuments(
            {
                ".pages": self.pages,
                ".key": self.keynote,
                ".numbers": self.numbers,
            },
            FakeKeeper(),
            self.foundation,
            poll_s=0.0,
            timeout_s=1.0,
        )
        tools = IWorkTools(
            documents,
            PagesDocument(self.pages),
            KeynoteDocument(self.keynote),
            NumbersDocument(self.numbers),
            IWorkContent(),
            self.stage,
            "Denis",
            check.reason,
            check.write_reason,
            guard,
            lambda: self.task,
        )
        self.tools_set = tools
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


async def test_a_shared_table_op_reaches_the_content_engine_with_the_app_name(tmp_path):
    harness = Harness(tmp_path)
    path = os.path.realpath(harness.work / "s.numbers")
    await harness.call("numbers_edit", path=path, op="merge", range="B2:C3")
    script, args = harness.numbers.calls[-1]
    assert script == EDIT and args == (path, "merge", '{"range": "B2:C3"}', "Numbers")


async def test_a_media_file_outside_the_read_rules_answers_the_policy(tmp_path):
    harness = Harness(tmp_path / "home")
    path = str(harness.work / "s.numbers")
    reply = await harness.call(
        "numbers_edit", path=path, op="add_item", item="image", file=str(tmp_path / "x.png")
    )
    assert "outside the readable folders" in reply
    assert harness.numbers.calls == []


async def test_a_password_reaches_only_the_script_argv(tmp_path):
    harness = Harness(tmp_path)
    path = os.path.realpath(harness.work / "a.pages")
    secret = "tulip-7731"
    lines: list[str] = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        reply = await harness.call("iwork_save", path=path, password=secret, hint="flower")
        readback, run = harness.staged[0]
        assert PASSWORD not in [script for script, _ in harness.pages.calls]
        outcome = await run()
        step = StepLine.of(
            ToolCall(
                name="mcp__jarvis__iwork_save", input={"path": path, "password": secret}, id="t"
            )
        )
    finally:
        logger.remove(sink)
    assert reply.startswith("Staged as A-1.") and "Set a password on the Pages document" in readback
    assert (PASSWORD, (path, "set", secret, "flower")) in harness.pages.calls
    assert all(secret not in text for text in [reply, readback, outcome, step, *lines])


async def test_a_slideshow_moves_only_for_the_task_that_started_it_and_stops_at_its_end(tmp_path):
    harness = Harness(tmp_path)
    deck = os.path.realpath(harness.work / "d.key")
    refused = await harness.call("keynote_edit", path=deck, op="play", action="next")
    await harness.call("keynote_edit", path=deck, op="play", action="start", n=1)
    harness.task = "T-2"
    other = await harness.call("keynote_edit", path=deck, op="play", action="stop")
    harness.task = "T-1"
    harness.keynote.calls.clear()
    await harness.tools_set.end("T-1")
    assert "acts on a show this task started" in refused and "acts on a show" in other
    assert json.loads(harness.keynote.calls[-1][1][2]) == {"action": "stop"}


async def test_an_approved_password_change_opens_the_document_first(tmp_path):
    harness = Harness(tmp_path)
    path = os.path.realpath(harness.work / "a.pages")
    await harness.call("iwork_save", path=path, password="tulip", hint="")
    harness.pages.calls.clear()
    await harness.staged[0][1]()
    assert harness.pages.calls[0] == (OPEN, (path,))


async def test_remove_password_without_the_password_answers_what_it_takes(tmp_path):
    harness = Harness(tmp_path)
    path = os.path.realpath(harness.work / "a.pages")
    reply = await harness.call("iwork_save", path=path, remove_password=True)
    assert reply == "remove_password takes password."
    assert harness.pages.calls == []


async def test_export_options_reach_the_script_and_a_password_export_stages(tmp_path):
    harness = Harness(tmp_path)
    path = os.path.realpath(harness.work / "a.pages")
    plain = os.path.realpath(harness.work / "a.pdf")
    locked = os.path.realpath(harness.work / "b.pdf")
    options = {"image_quality": "Best", "include_comments": True}
    await harness.call("iwork_export", path=path, to=plain, format="PDF", options=options)
    sent = harness.pages.calls[-1]
    reply = await harness.call(
        "iwork_export", path=path, to=locked, format="PDF", options={"password": "tulip"}
    )
    assert sent[0] == EXPORT and json.loads(sent[1][3]) == options
    assert reply.startswith("Staged as A-1.") and "tulip" not in reply
    await harness.staged[0][1]()
    assert harness.pages.calls[-1][1][3] == '{"password": "tulip"}'
