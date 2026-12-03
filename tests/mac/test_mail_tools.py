import datetime
import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.mac.mail_header import MailHeader
from jarvis.mac.mail_search_result import MailSearchResult
from jarvis.mac.mail_tools import MailTools
from jarvis.mac.send_approval import SendApproval
from jarvis.sdk.tool_reply import text

A_MOMENT = datetime.datetime(2026, 11, 14, 9, 30).timestamp()


class FakeReader:
    """Stand-in for `MailReader` that replays answers and records every call."""

    def __init__(
        self,
        count: int = 0,
        headers: list[MailHeader] | None = None,
        accounts: list[dict] | None = None,
        body: str = "",
        header: MailHeader | None = None,
        search_error: Exception | None = None,
        skipped: list[str] | None = None,
    ):
        self._skipped = skipped or []
        self._count = count
        self._headers = headers or []
        self._accounts = accounts or []
        self._body = body
        self._header = header or a_header()
        self._search_error = search_error
        self.unread_calls: list[tuple[int, str, str]] = []
        self.search_days = 90
        self.search_box_s = 15.0
        self.search_calls: list[tuple[str, int, str, str, bool, int | None]] = []
        self.read_calls: list[tuple[int, str, str]] = []
        self.read_flags: list[tuple[bool, bool, bool]] = []
        self.header_calls: list[tuple[str, str, str]] = []
        self.account_calls = 0

    async def unread(
        self, n: int, account: str = "", mailbox: str = "inbox"
    ) -> tuple[int, list[MailHeader]]:
        """Records the call and returns the scripted count and headers."""
        self.unread_calls.append((n, account, mailbox))
        return self._count, _addressed(self._headers, account, mailbox)

    async def search(
        self,
        query: str,
        n: int,
        account: str = "",
        mailbox: str = "inbox",
        unread_only: bool = False,
        days: int | None = None,
    ) -> MailSearchResult:
        """Records the call and returns the scripted headers, or raises the scripted error."""
        self.search_calls.append((query, n, account, mailbox, unread_only, days))
        if self._search_error is not None:
            raise self._search_error
        return MailSearchResult(
            headers=_addressed(self._headers, account, mailbox), skipped=self._skipped
        )

    async def read(
        self,
        message_id: int,
        account: str = "",
        mailbox: str = "inbox",
        headers: bool = False,
        source: bool = False,
        show: bool = False,
    ) -> str:
        """Records the call and its flags and returns the body."""
        self.read_calls.append((message_id, account, mailbox))
        self.read_flags.append((headers, source, show))
        return self._body

    async def accounts(self) -> list[dict]:
        """Records the call and returns the scripted accounts."""
        self.account_calls += 1
        return list(self._accounts)

    async def signatures(self) -> list[str]:
        """Returns two signature names."""
        return ["Work", "Home"]

    async def addresses(self) -> set[str]:
        """Returns the owner's address."""
        return {"alex@example.com"}

    async def header(
        self, message_id: str, account: str = "", mailbox: str = "inbox"
    ) -> MailHeader:
        """Records the call and returns the scripted header, addressed as asked."""
        self.header_calls.append((message_id, account, mailbox))
        return self._header.model_copy(update={"account": account, "mailbox": mailbox})


class FakeLister:
    """Stand-in for `MailLister` that replays answers and records every call."""

    def __init__(
        self,
        mailboxes: list[dict] | None = None,
        total: int = 0,
        headers: list[MailHeader] | None = None,
        thread: list[MailHeader] | None = None,
        skipped: int = 0,
    ):
        self._mailboxes = mailboxes or []
        self._total = total
        self._headers = headers or []
        self._thread = [a_header()] if thread is None else thread
        self._skipped = skipped
        self.list_calls: list[tuple[int, int, str, str, bool, bool]] = []
        self.thread_calls: list[tuple[int, str, str]] = []
        self.places: dict[int, tuple[str, str]] = {}

    async def mailboxes(self) -> list[dict]:
        """Returns the scripted mailboxes."""
        return list(self._mailboxes)

    async def messages(
        self,
        n: int,
        offset: int = 0,
        account: str = "",
        mailbox: str = "inbox",
        unread_only: bool = False,
        flagged_only: bool = False,
    ) -> tuple[int, list[MailHeader]]:
        """Records the call and returns the scripted total and headers."""
        self.list_calls.append((n, offset, account, mailbox, unread_only, flagged_only))
        return self._total, _addressed(self._headers, account, mailbox)

    async def thread(
        self, message_id: int, account: str = "", mailbox: str = "inbox"
    ) -> tuple[list[MailHeader], int]:
        """Records the call and returns the scripted thread and skip count."""
        self.thread_calls.append((message_id, account, mailbox))
        return list(self._thread), self._skipped


class FakeEditor:
    """Stand-in for `MailEditor` that records the states and moves it is given."""

    def __init__(self, trash: set[tuple[str, str]] | None = None, draft_body: str = "Here."):
        self.trash = trash or set()
        self.draft_body = draft_body
        self.mark_calls: list[
            tuple[int, str, str, bool | None, bool | None, str | None, bool | None]
        ] = []
        self.move_calls: list[tuple[int, str, str, str, str]] = []
        self.copy_calls: list[tuple[int, str, str, str, str]] = []
        self.compose_calls: list[
            tuple[list[str], list[str], list[str], str, str, str, list[str], str]
        ] = []
        self.check_calls: list[tuple[str, bool]] = []
        self.reads: list[tuple[int, str, int | None]] = []
        self.add_calls: list[tuple[str, str]] = []
        self.mailbox_calls: list[tuple[str, ...]] = []
        self.draft_calls: list[tuple[Any, ...]] = []
        self.open_calls: list[tuple[Any, ...]] = []
        self.deleted: list[int] = []
        self.discarded: tuple[int, str, int | None] | None = None
        self.saved: list[tuple[int, str, str, str]] = []
        self.colors: list[str | None] = []

    async def mark(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        read: bool | None = None,
        flagged: bool | None = None,
        flag_color: str | None = None,
        junk: bool | None = None,
        color: str | None = None,
    ) -> str:
        """Records the call and returns a line naming the message."""
        self.mark_calls.append((message_id, account, mailbox, read, flagged, flag_color, junk))
        self.colors.append(color)
        return f"Message {message_id}: changed."

    async def save_attachments(
        self, message_id: int, account: str, mailbox: str, folder: str
    ) -> list[str]:
        """Records the call and returns one saved path."""
        self.saved.append((message_id, account, mailbox, folder))
        return [f"{folder}/report.pdf"]

    async def rename_mailbox(self, account: str, name: str, new_name: str) -> str:
        """Records the rename and returns a line."""
        self.mailbox_calls.append(("rename", account, name, new_name))
        return f"Renamed {name} to {new_name}."

    async def move_mailbox(
        self, account: str, name: str, to_account: str, to_mailbox: str
    ) -> str:
        """Records the move and returns a line."""
        self.mailbox_calls.append(("move", account, name, to_account, to_mailbox))
        return f"Moved {name}."

    async def import_mailbox(self, path: str) -> str:
        """Records the import and returns a line."""
        self.mailbox_calls.append(("import", path))
        return f"Imported {path}."

    async def is_trash(self, to_account: str, to_mailbox: str) -> bool:
        """Reports whether the destination is scripted as a trash mailbox."""
        return (to_account, to_mailbox) in self.trash

    async def move(
        self, message_id: int, account: str, mailbox: str, to_account: str, to_mailbox: str
    ) -> str:
        """Records the call and returns a line naming where the message went."""
        self.move_calls.append((message_id, account, mailbox, to_account, to_mailbox))
        return f"Moved message {message_id} to {to_account}/{to_mailbox}."

    async def copy(
        self, message_id: int, account: str, mailbox: str, to_account: str, to_mailbox: str
    ) -> str:
        """Records the call and returns a line naming where the copy went."""
        self.copy_calls.append((message_id, account, mailbox, to_account, to_mailbox))
        return f"Copied message {message_id} to {to_account}/{to_mailbox}."

    async def open_draft(
        self,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        sender: str = "",
        attachments: list[str] | None = None,
        signature: str = "",
    ) -> int:
        """Records the new draft and returns its position."""
        self.open_calls.append((to, cc, bcc, subject, sender, attachments or [], signature))
        return 3

    async def open_reply(self, message_id: int, account: str, mailbox: str, reply_all: bool) -> str:
        """Records the reply draft and returns a line naming it."""
        self.draft_calls.append(("reply", message_id, account, mailbox, reply_all))
        return "Opened the draft draft:9 «Re: Plans»."

    async def open_forward(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Records the forward draft and returns a line naming it."""
        self.draft_calls.append(("forward", message_id, account, mailbox, to))
        return "Opened the draft draft:10 «Fwd: Plans»."

    async def check_draft(self, draft: int, subject: str) -> None:
        """Records the position and subject checked."""
        self.draft_calls.append(("check", draft, subject))

    async def focus_body(self, subject: str):
        """Records that the caret went to the body of the window titled `subject`."""
        self.draft_calls.append(("focus", subject))

    async def draft(self, draft: int, subject: str, previous: int | None = None) -> dict[str, Any]:
        """Returns one open draft with an attachment, saved as copy 12."""
        self.reads.append((draft, subject, previous))
        return {
            "id": 12,
            "sender": "maya@work.example",
            "subject": subject,
            "body": self.draft_body,
            "to": ["anna@example.com"],
            "cc": [],
            "bcc": [],
            "attachments": 1,
        }

    async def save_draft(self, draft: int, subject: str) -> str:
        """Records the save and returns a line naming the saved copy."""
        self.draft_calls.append(("save", draft, subject))
        return f"Saved the draft draft:{draft} «{subject}» in Drafts as id:12."

    async def discard_draft(self, draft: int, subject: str, message_id: int | None = None) -> str:
        """Records the discard and returns a line naming the draft."""
        self.discarded = (draft, subject, message_id)
        return f"Discarded the draft draft:{draft} «{subject}»."

    async def delete_draft(self, message_id: int) -> str:
        """Records the deletion and returns a line naming the saved draft."""
        self.deleted.append(message_id)
        return f"Deleted the saved draft id:{message_id}."

    async def drafts(self) -> dict[str, list[dict[str, Any]]]:
        """Returns one open draft and one saved draft."""
        return {
            "open": [
                {"draft": 7, "subject": "Test", "to": ["anna@example.com"], "body": "Hi"}
            ],
            "saved": [
                {
                    "id": 12,
                    "account": "work",
                    "subject": "Plans",
                    "to": ["ann@example.com"],
                    "date": A_MOMENT,
                }
            ],
        }

    async def check(self, account: str = "", sync: bool = False) -> str:
        """Records the call and returns a line saying Mail is checking."""
        self.check_calls.append((account, sync))
        return "Mail is checking for new mail."

    async def add_mailbox(self, account: str, name: str) -> str:
        """Records the call and returns a line naming the mailbox."""
        self.add_calls.append((account, name))
        return f"Added the mailbox {name} to {account}."


class FakeSender:
    """Stand-in for `MailSender` that records each draft sent, redirect and delete."""

    def __init__(self):
        self.trash_calls: list[tuple[int, str, str]] = []
        self.delete_calls: list[tuple[str, str]] = []
        self.redirect_calls: list[tuple[int, str, str, list[str]]] = []
        self.sent_drafts: list[int] = []

    async def redirect(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Records the redirect and returns a line naming the recipients."""
        self.redirect_calls.append((message_id, account, mailbox, to))
        return f"Redirected message {message_id} to {', '.join(to)}."

    async def send_draft(self, draft: int, subject: str) -> str:
        """Records the draft sent and returns a line naming it."""
        self.sent_drafts.append(draft)
        return f"Sent the draft draft:{draft} «{subject}»."

    async def trash(self, message_id: int, account: str, mailbox: str) -> str:
        """Records the move to the Trash and returns a line naming the message."""
        self.trash_calls.append((message_id, account, mailbox))
        return f"Moved message {message_id} to the Trash."

    async def delete_mailbox(self, account: str, name: str) -> str:
        """Records the mailbox deletion and returns a line naming it."""
        self.delete_calls.append((account, name))
        return f"Deleted the mailbox {name} from {account}."


class FakeStage:
    """Stand-in for the approval gate that records each read-back and its run."""

    def __init__(self):
        self.readbacks: list[str] = []
        self.runs: list[Callable[[], Awaitable[str]]] = []

    async def send(
        self,
        tool: str,
        args: dict[str, Any],
        preview: str,
        run: Callable[[], Awaitable[str]],
        changed: str | None = None,
    ) -> dict[str, Any]:
        """Records the preview and the run and answers a staged reply."""
        self.readbacks.append(preview)
        self.runs.append(run)
        return text("Staged as A-1")


class FakeTyper:
    """Stand-in for `TextTyper` that records each paste and the app it was meant for."""

    def __init__(self):
        self.puts: list[tuple[str, str]] = []

    async def put(self, text: str, app: str) -> str:
        """Records the paste and returns a line saying where it went."""
        self.puts.append((text, app))
        return f"Pasted {len(text)} characters into Mail."


class FakeReadable:
    """Answers each path with the reason it holds, or None for a readable one."""

    def __init__(self, reasons: dict[str, str] | None = None):
        self.reasons = reasons or {}
        self.asked: list[str] = []

    async def __call__(self, path: str) -> str | None:
        """Records the path and returns the reason it holds for it."""
        self.asked.append(path)
        return self.reasons.get(path)


def a_header() -> MailHeader:
    return MailHeader(
        message_id=7,
        sender="Maya <maya@example.com>",
        subject="Quarterly plan",
        received_ts=A_MOMENT,
    )


def mail_tools(
    reader: FakeReader | None = None,
    lister: FakeLister | None = None,
    editor: FakeEditor | None = None,
    sender: FakeSender | None = None,
    stage: FakeStage | None = None,
    readable: Callable[[str], Awaitable[str | None]] | None = None,
    writable: Callable[[str], Awaitable[str | None]] | None = None,
    typer: FakeTyper | None = None,
) -> MailTools:
    return MailTools(
        reader or FakeReader(),
        lister or FakeLister(),
        editor or FakeEditor(),
        sender or FakeSender(),
        typer or FakeTyper(),
        stage or FakeStage(),
        datetime.datetime.fromtimestamp,
        readable or FakeReadable(),
        writable or FakeReadable(),
    )


def find(tools: MailTools, name: str):
    return next(definition for definition in tools.tools() if definition.name == name)


def staged_line(readback: str) -> str:
    return "Staged as A-1"


def _addressed(headers: list[MailHeader], account: str, mailbox: str) -> list[MailHeader]:
    return [
        header.model_copy(update={"account": account, "mailbox": mailbox})
        for header in headers
    ]


def test_tools_returns_every_mail_tool():
    names = [definition.name for definition in mail_tools().tools()]
    assert names == [
        "mail_accounts",
        "mail_mailboxes",
        "mail_list",
        "mail_unread",
        "mail_search",
        "mail_thread",
        "mail_read",
        "mail_mark",
        "mail_move",
        "mail_copy",
        "mail_check",
        "mail_mailbox_add",
        "mail_delete",
        "mail_mailbox_delete",
        "mail_send",
        "mail_draft_open",
        "mail_draft_text",
        "mail_draft_save",
        "mail_draft_discard",
        "mail_drafts",
        "mail_draft_delete",
        "mail_redirect",
    ]


async def test_mail_unread_lists_the_unified_inbox_newest_first():
    reader = FakeReader(count=3, headers=[a_header()])
    result = await find(mail_tools(reader), "mail_unread").handler({"n": 5})
    assert reader.unread_calls == [(5, "", "inbox")]
    assert result["content"][0]["text"] == (
        "3 unread.\n"
        "id:7 inbox Sat 14 Nov 09:30 from Maya <maya@example.com>: Quarterly plan"
    )


async def test_mail_search_passes_the_query_and_unread_only():
    reader = FakeReader(headers=[a_header()])
    result = await find(mail_tools(reader), "mail_search").handler(
        {
            "query": "plan",
            "n": 4,
            "account": "work",
            "mailbox": "Archive",
            "unread_only": True,
            "days": 30,
        }
    )
    assert reader.search_calls == [("plan", 4, "work", "Archive", True, 30)]
    assert result["content"][0]["text"] == (
        "id:7 work/Archive Sat 14 Nov 09:30 from Maya <maya@example.com>: Quarterly plan"
    )


async def test_a_search_past_its_limit_asks_for_a_specific_word():
    reader = FakeReader(search_error=TimeoutError())
    result = await find(mail_tools(reader), "mail_search").handler({"query": "invoice"})
    answer = result["content"][0]["text"]
    assert "ran past 15 s" in answer
    assert "more specific word" in answer


async def test_a_search_names_the_inboxes_it_skipped():
    reader = FakeReader(headers=[a_header()], skipped=["work", "home"])
    result = await find(mail_tools(reader), "mail_search").handler({"query": "the"})
    last = result["content"][0]["text"].splitlines()[-1]
    assert "Skipped" in last
    assert "work, home" in last


async def test_mail_read_heads_the_body_with_the_listed_sender():
    reader = FakeReader(headers=[a_header()], body="Here is the plan.")
    tools = mail_tools(reader)
    await find(tools, "mail_unread").handler({"n": 5})
    result = await find(tools, "mail_read").handler({"message_id": 7})
    assert reader.read_calls == [(7, "", "inbox")]
    assert result["content"][0]["text"] == (
        "[Mail from Maya <maya@example.com>, written by the sender]\nHere is the plan."
    )


async def test_mail_accounts_lists_each_account_and_its_mailboxes():
    accounts = [
        {
            "name": "work",
            "emailAddresses": ["maya@work.example"],
            "mailboxes": [
                {"name": "Inbox", "unreadCount": 3},
                {"name": "Archive", "unreadCount": 0},
            ],
        }
    ]
    reader = FakeReader(accounts=accounts)
    result = await find(mail_tools(reader), "mail_accounts").handler({})
    assert reader.account_calls == 1
    assert result["content"][0]["text"] == (
        "work: maya@work.example; mailboxes Inbox (3 unread), Archive (0 unread)\n"
        "Signatures: Work, Home"
    )


async def test_mail_accounts_answers_a_failed_read_as_its_text():
    reader = FakeReader()

    async def fail() -> list[dict]:
        raise TimeoutError("Mail did not answer in time.")

    reader.accounts = fail
    result = await find(mail_tools(reader), "mail_accounts").handler({})
    assert result["content"][0]["text"] == "Mail did not answer in time."


async def test_mail_unread_answers_a_failed_read_as_its_text():
    reader = FakeReader()

    async def fail(n: int, account: str = "", mailbox: str = "inbox"):
        raise ValueError("No mailbox named inbox in account work.")

    reader.unread = fail
    result = await find(mail_tools(reader), "mail_unread").handler({})
    assert result["content"][0]["text"] == "No mailbox named inbox in account work."


async def test_mail_drafts_answers_a_failed_listing_as_its_text():
    editor = FakeEditor()

    async def fail() -> dict:
        raise TimeoutError("Mail did not answer in time.")

    editor.drafts = fail
    result = await find(mail_tools(editor=editor), "mail_drafts").handler({})
    assert result["content"][0]["text"] == "Mail did not answer in time."


async def test_mail_mark_sets_the_states_given():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_mark").handler(
        {
            "message_id": 7,
            "account": "work",
            "mailbox": "Archive",
            "read": True,
            "flag_color": "red",
        }
    )
    assert editor.mark_calls == [(7, "work", "Archive", True, None, "red", None)]
    assert result["content"][0]["text"] == "Message 7: changed."


async def test_mail_move_files_the_message_in_another_mailbox():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_move").handler(
        {
            "message_id": 7,
            "account": "work",
            "mailbox": "Archive",
            "to_account": "work",
            "to_mailbox": "Later",
        }
    )
    assert editor.move_calls == [(7, "work", "Archive", "work", "Later")]
    assert result["content"][0]["text"] == "Moved message 7 to work/Later."


async def test_a_move_to_a_german_trash_is_refused_with_a_reply_naming_mail_delete():
    editor = FakeEditor(trash={("iCloud", "Papierkorb")})
    sender = FakeSender()
    result = await find(mail_tools(editor=editor, sender=sender), "mail_move").handler(
        {"message_id": 7, "to_account": "iCloud", "to_mailbox": "Papierkorb"}
    )
    assert editor.move_calls == []
    assert sender.trash_calls == []
    assert "mail_delete" in result["content"][0]["text"]


async def test_mail_copy_calls_the_editor():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_copy").handler(
        {
            "message_id": 7,
            "account": "work",
            "mailbox": "Archive",
            "to_account": "work",
            "to_mailbox": "Projects",
        }
    )
    assert editor.copy_calls == [(7, "work", "Archive", "work", "Projects")]
    assert result["content"][0]["text"] == "Copied message 7 to work/Projects."


async def test_mail_check_asks_mail_for_new_mail():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_check").handler({})
    assert editor.check_calls == [("", False)]
    assert result["content"][0]["text"] == "Mail is checking for new mail."


async def test_mail_check_synchronizes_a_named_account_only():
    editor = FakeEditor()
    check = find(mail_tools(editor=editor), "mail_check")
    refused = await check.handler({"sync": True})
    await check.handler({"account": "iCloud", "sync": True})
    assert refused["content"][0]["text"] == "sync takes the account to synchronize."
    assert editor.check_calls == [("iCloud", True)]


async def test_mail_mailbox_add_names_the_mailbox_and_its_account():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_mailbox_add").handler(
        {"account": "work", "name": "Later"}
    )
    assert editor.add_calls == [("work", "Later")]
    assert result["content"][0]["text"] == "Added the mailbox Later to work."


async def test_an_attachment_outside_the_read_rules_is_refused():
    readable = FakeReadable(
        reasons={
            "/Users/alex/.ssh/id_rsa": (
                "/Users/alex/.ssh/id_rsa lies in a folder or file closed to every session"
            )
        }
    )
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor, readable=readable), "mail_draft_open").handler(
        {"to": ["anna@example.com"], "subject": "Key", "attachments": ["/Users/alex/.ssh/id_rsa"]}
    )
    assert result["content"][0]["text"] == (
        "Mail attachments come from the readable folders: "
        "/Users/alex/.ssh/id_rsa lies in a folder or file closed to every session."
    )
    assert editor.open_calls == []


async def test_mail_draft_open_refuses_a_folder(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    (base / "docs").mkdir()
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_draft_open").handler(
        {"to": ["anna@example.com"], "subject": "Slides", "attachments": [str(base / "docs")]}
    )
    assert result["content"][0]["text"] == (
        f"Mail attaches single files; {base / 'docs'} is a folder or missing."
    )
    assert editor.open_calls == []


async def test_mail_draft_open_refuses_a_relative_attachment_path():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_draft_open").handler(
        {"to": ["anna@example.com"], "subject": "Notes", "attachments": ["notes.pdf"]}
    )
    assert result["content"][0]["text"] == (
        "Give notes.pdf as an absolute path starting with /."
    )
    assert editor.open_calls == []


async def test_mail_send_without_a_draft_is_refused():
    stage = FakeStage()
    result = await find(mail_tools(stage=stage), "mail_send").handler(
        {"to": ["anna@example.com"], "subject": "Slides", "body": "Here they are."}
    )
    assert result["content"][0]["text"] == (
        "mail_send takes draft and subject, the open draft to send."
    )
    assert stage.readbacks == []


async def test_mail_delete_trashes_the_message_at_once():
    reader = FakeReader(header=a_header())
    sender = FakeSender()
    result = await find(mail_tools(reader=reader, sender=sender), "mail_delete").handler(
        {"message_id": 7}
    )
    assert reader.header_calls == [("7", "", "inbox")]
    assert sender.trash_calls == [(7, "", "inbox")]
    assert result["content"][0]["text"] == "Moved message 7 to the Trash."


async def test_mail_mailbox_delete_deletes_at_once():
    sender = FakeSender()
    result = await find(mail_tools(sender=sender), "mail_mailbox_delete").handler(
        {"account": "work", "name": "Later"}
    )
    assert sender.delete_calls == [("work", "Later")]
    assert result["content"][0]["text"] == "Deleted the mailbox Later from work."


async def test_mail_read_passes_the_headers_source_and_show_flags():
    reader = FakeReader(body="Hi.")
    await find(mail_tools(reader), "mail_read").handler(
        {"message_id": 7, "headers": True, "source": True, "show": True}
    )
    assert reader.read_flags == [(True, True, True)]


async def test_mail_read_saves_attachments_into_a_writable_folder(tmp_path):
    folder = os.path.realpath(tmp_path)
    editor = FakeEditor()
    writable = FakeReadable()
    result = await find(
        mail_tools(FakeReader(body="Hi."), editor=editor, writable=writable), "mail_read"
    ).handler({"message_id": 7, "account": "work", "save_attachments_to": str(tmp_path)})
    assert writable.asked == [folder]
    assert editor.saved == [(7, "work", "inbox", folder)]
    assert result["content"][0]["text"].endswith(f"[Saved: {folder}/report.pdf]")


async def test_mail_read_refuses_a_folder_outside_the_write_rules(tmp_path):
    folder = os.path.realpath(tmp_path)
    editor = FakeEditor()
    writable = FakeReadable(reasons={folder: f"{folder} lies outside the write folders"})
    result = await find(mail_tools(editor=editor, writable=writable), "mail_read").handler(
        {"message_id": 7, "save_attachments_to": folder}
    )
    assert result["content"][0]["text"] == (
        f"Attachments are saved into the write folders: {folder} lies outside the "
        "write folders."
    )
    assert editor.saved == []


async def test_mail_mark_passes_the_background_colour():
    editor = FakeEditor()
    await find(mail_tools(editor=editor), "mail_mark").handler(
        {"message_id": 7, "color": "yellow"}
    )
    assert editor.colors == ["yellow"]


async def test_mailbox_ops_rename_move_and_import_through_the_read_rules(tmp_path):
    archive = Path(os.path.realpath(tmp_path)) / "old.mbox"
    archive.mkdir()
    editor = FakeEditor()
    readable = FakeReadable()
    tool = find(mail_tools(editor=editor, readable=readable), "mail_mailbox_add")
    await tool.handler({"op": "rename", "account": "work", "name": "Old", "new_name": "New"})
    await tool.handler(
        {"op": "move", "account": "work", "name": "New", "to_account": "work", "to_mailbox": "A"}
    )
    await tool.handler({"op": "import", "path": str(archive)})
    missing = await tool.handler({"op": "rename", "account": "work"})
    assert editor.mailbox_calls == [
        ("rename", "work", "Old", "New"),
        ("move", "work", "New", "work", "A"),
        ("import", str(archive)),
    ]
    assert readable.asked == [str(archive)]
    assert missing["content"][0]["text"] == "rename takes name, new_name."


async def test_mail_redirect_stages_a_redirect_and_logs_it_without_a_body():
    sender = FakeSender()
    stage = FakeStage()
    await find(mail_tools(sender=sender, stage=stage), "mail_redirect").handler(
        {"message_id": 7, "to": ["bo@example.com"]}
    )
    assert stage.readbacks == [
        "Redirect from the account that received it to bo@example.com «Quarterly plan» from "
        "Maya <maya@example.com>; the message keeps its original sender."
    ]
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}")
    try:
        assert await stage.runs[0]() == "Redirected message 7 to bo@example.com."
    finally:
        logger.remove(sink)
    assert [line.strip() for line in lines] == [
        "Mail redirect submitted: id=message:7",
        "Mail redirect outcome: ok, id=message:7",
    ]
    assert sender.redirect_calls == [(7, "", "inbox", ["bo@example.com"])]


async def test_mail_draft_open_of_a_new_message_asks_for_its_subject():
    result = await find(mail_tools(editor=FakeEditor()), "mail_draft_open").handler(
        {"to": ["anna@example.com"]}
    )
    assert result["content"][0]["text"] == "mail_draft_open takes subject for a new message."


async def test_mail_draft_open_creates_a_new_draft_with_its_fields(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    slides = base / "slides.pdf"
    slides.write_text("pdf")
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_draft_open").handler(
        {
            "to": ["anna@example.com"],
            "cc": ["bo@example.com"],
            "subject": "Slides",
            "from": "maya@work.example",
            "attachments": [str(slides)],
            "signature": "Work",
        }
    )
    assert editor.open_calls == [
        (
            ["anna@example.com"],
            ["bo@example.com"],
            [],
            "Slides",
            "maya@work.example",
            [str(slides)],
            "Work",
        )
    ]
    assert result["content"][0]["text"] == (
        "Opened the draft draft:3 «Slides» in Mail's window in front."
    )


async def test_mail_draft_open_opens_a_reply_and_a_forward():
    editor = FakeEditor()
    open_draft = find(mail_tools(editor=editor), "mail_draft_open")
    await open_draft.handler({"reply_to": 7, "reply_all": True})
    await open_draft.handler({"forward_of": 7, "to": ["bo@example.com"]})
    assert editor.draft_calls == [
        ("reply", 7, "", "inbox", True),
        ("forward", 7, "", "inbox", ["bo@example.com"]),
    ]


async def test_mail_draft_text_pastes_through_the_typer_for_every_kind_of_draft():
    editor = FakeEditor()
    typer = FakeTyper()
    text_tool = find(mail_tools(editor=editor, typer=typer), "mail_draft_text")
    reply = await text_tool.handler(
        {"draft": 9, "subject": "Re: Plans", "body": "Friday works."}
    )
    new = await text_tool.handler({"draft": 3, "subject": "Slides", "body": "Hello."})
    assert editor.draft_calls == [
        ("check", 9, "Re: Plans"),
        ("focus", "Re: Plans"),
        ("check", 3, "Slides"),
        ("focus", "Slides"),
    ]
    assert typer.puts == [("Friday works.", "com.apple.mail"), ("Hello.", "com.apple.mail")]
    assert reply["content"][0]["text"] == (
        "Draft draft:9 «Re: Plans»: Pasted 13 characters into Mail."
    )
    assert new["content"][0]["text"] == "Draft draft:3 «Slides»: Pasted 6 characters into Mail."


async def test_mail_draft_text_pastes_nothing_when_the_focus_check_refuses():
    editor = FakeEditor()
    typer = FakeTyper()

    async def refuse(subject: str) -> None:
        raise ValueError(f"The Mail window in front is not «{subject}»; nothing was pasted.")

    editor.focus_body = refuse
    result = await find(mail_tools(editor=editor, typer=typer), "mail_draft_text").handler(
        {"draft": 3, "subject": "Slides", "body": "Hello."}
    )
    assert result["content"][0]["text"] == (
        "The Mail window in front is not «Slides»; nothing was pasted."
    )
    assert typer.puts == []


async def test_mail_draft_save_saves_the_draft_at_once():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_draft_save").handler(
        {"draft": 4, "subject": "Plans"}
    )
    assert editor.draft_calls == [("save", 4, "Plans")]
    assert result["content"][0]["text"] == "Saved the draft draft:4 «Plans» in Drafts as id:12."


async def test_mail_draft_discard_closes_the_open_draft_at_once():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_draft_discard").handler(
        {"draft": 7, "subject": "Test", "message_id": 12}
    )
    assert result["content"][0]["text"] == "Discarded the draft draft:7 «Test»."
    assert editor.discarded == (7, "Test", 12)


async def test_mail_drafts_lists_the_open_and_the_saved_drafts():
    result = await find(mail_tools(editor=FakeEditor()), "mail_drafts").handler({})
    lines = result["content"][0]["text"].split("\n")
    assert lines[0] == "draft:7 «Test» to anna@example.com; begins «Hi»"
    assert lines[1].startswith("id:12 work/Drafts ")
    assert lines[1].endswith("«Plans» to ann@example.com")


async def test_mail_draft_delete_deletes_the_saved_draft_at_once():
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_draft_delete").handler({"message_id": 12})
    assert editor.deleted == [12]
    assert result["content"][0]["text"] == "Deleted the saved draft id:12."


async def test_mail_send_of_an_open_draft_stages_its_own_read_back():
    sender = FakeSender()
    stage = FakeStage()
    result = await find(mail_tools(sender=sender, stage=stage), "mail_send").handler(
        {"draft": 4, "subject": "Slides"}
    )
    readback = (
        "Send the open draft draft:4 from maya@work.example to anna@example.com; cc none; "
        "bcc none; subject «Slides»; body «Here.»; 1 attached files; saved copy id:12."
    )
    assert result["content"][0]["text"].startswith(staged_line(readback))
    assert sender.sent_drafts == []
    assert await stage.runs[0]() == "Sent the draft draft:4 «Slides»."
    assert sender.sent_drafts == [4]


async def test_mail_send_sends_when_the_saved_copy_matches_the_read_back():
    editor = FakeEditor()
    sender = FakeSender()
    send = find(mail_tools(editor=editor, sender=sender, stage=SendApproval()), "mail_send")
    staged = await send.handler({"draft": 4, "subject": "Slides"})
    code = re.search(r"Code: (\w+),", staged["content"][0]["text"]).group(1)
    result = await send.handler({"draft": 4, "subject": "Slides", "confirm": code})
    assert result["content"][0]["text"] == "Sent the draft draft:4 «Slides»."
    assert sender.sent_drafts == [4]


async def test_mail_send_confirm_passes_the_saved_copy_id_its_preview_named():
    editor = FakeEditor()
    sender = FakeSender()
    send = find(mail_tools(editor=editor, sender=sender, stage=SendApproval()), "mail_send")
    staged = await send.handler({"draft": 4, "subject": "Slides"})
    assert "Saved copy id:12;" in staged["content"][0]["text"]
    code = re.search(r"Code: (\w+),", staged["content"][0]["text"]).group(1)
    result = await send.handler(
        {"draft": 4, "subject": "Slides", "previous": 12, "confirm": code}
    )
    assert editor.reads == [(4, "Slides", None), (4, "Slides", 12)]
    assert result["content"][0]["text"] == "Sent the draft draft:4 «Slides»."


async def test_mail_send_refuses_a_draft_that_changed_since_its_read_back():
    editor = FakeEditor()
    sender = FakeSender()
    send = find(mail_tools(editor=editor, sender=sender, stage=SendApproval()), "mail_send")
    staged = await send.handler({"draft": 4, "subject": "Slides"})
    code = re.search(r"Code: (\w+),", staged["content"][0]["text"]).group(1)
    editor.draft_body = "Changed after the read-back."
    result = await send.handler({"draft": 4, "subject": "Slides", "confirm": code})
    assert result["content"][0]["text"] == "The draft changed since the read-back; ask again."
    assert sender.sent_drafts == []


async def test_mail_send_of_a_draft_asks_for_its_subject():
    result = await find(mail_tools(), "mail_send").handler({"draft": 4})
    assert result["content"][0]["text"] == (
        "mail_send takes subject with draft, the subject of the open draft."
    )


async def test_a_draft_with_an_unreadable_body_reads_back_the_window_and_the_quote():
    stage = FakeStage()
    await find(
        mail_tools(editor=FakeEditor(draft_body=""), stage=stage), "mail_send"
    ).handler({"draft": 9, "subject": "Re: Plans"})
    assert "body «" not in stage.readbacks[0]
    assert "the text is whatever the draft window shows, with Mail's quoted original" in (
        stage.readbacks[0]
    )


async def test_mail_mailboxes_lists_each_mailbox_with_its_counts():
    lister = FakeLister(
        mailboxes=[
            {"account": "", "name": "All Inboxes", "unread": 3},
            {"account": "iCloud", "name": "INBOX", "unread": 2},
            {"account": "On My Mac", "name": "Outbox", "unread": 0},
        ]
    )
    result = await find(mail_tools(lister=lister), "mail_mailboxes").handler({})
    assert result["content"][0]["text"] == (
        "All Inboxes: 3 unread\n"
        "iCloud/INBOX: 2 unread\n"
        "On My Mac/Outbox: 0 unread"
    )


async def test_mail_read_locates_the_message_in_the_mailbox_its_listing_gave():
    reader = FakeReader(body="Hi.")
    lister = FakeLister()
    lister.places[7] = ("work", "Archive")
    await find(mail_tools(reader, lister=lister), "mail_read").handler({"message_id": 7})
    assert reader.read_calls == [(7, "work", "Archive")]


async def test_mail_read_takes_the_account_and_mailbox_its_arguments_name():
    reader = FakeReader(body="Hi.")
    lister = FakeLister()
    lister.places[7] = ("work", "Archive")
    await find(mail_tools(reader, lister=lister), "mail_read").handler(
        {"message_id": 7, "account": "iCloud", "mailbox": "INBOX"}
    )
    assert reader.read_calls == [(7, "iCloud", "INBOX")]


async def test_mail_list_names_the_range_and_marks_the_states():
    read = a_header().model_copy(update={"message_id": 8, "read": True, "flagged": True})
    lister = FakeLister(total=14479, headers=[a_header(), read])
    result = await find(mail_tools(lister=lister), "mail_list").handler(
        {"n": 2, "offset": 40, "mailbox": "sent", "unread_only": True}
    )
    assert lister.list_calls == [(2, 40, "", "sent", True, False)]
    assert result["content"][0]["text"] == (
        "messages 41-42 of 14,479\n"
        "id:7 sent Sat 14 Nov 09:30 from Maya <maya@example.com>: Quarterly plan [unread]\n"
        "id:8 sent Sat 14 Nov 09:30 from Maya <maya@example.com>: Quarterly plan [flagged]"
    )


async def test_mail_list_defaults_to_twenty_from_the_unified_inbox():
    lister = FakeLister(total=1, headers=[a_header()])
    await find(mail_tools(lister=lister), "mail_list").handler({})
    assert lister.list_calls == [(20, 0, "", "inbox", False, False)]


async def test_mail_list_refuses_a_count_over_200():
    lister = FakeLister(total=1, headers=[a_header()])
    result = await find(mail_tools(lister=lister), "mail_list").handler({"n": 201})
    assert result["content"][0]["text"] == "mail_list takes n from 1 to 200."
    assert lister.list_calls == []


async def test_mail_list_says_when_the_offset_passes_the_end():
    lister = FakeLister(total=5)
    result = await find(mail_tools(lister=lister), "mail_list").handler({"offset": 10})
    assert result["content"][0]["text"] == "No message from offset 10; 5 match."


async def test_mail_thread_lists_the_thread_oldest_first():
    reply = a_header().model_copy(
        update={"message_id": 9, "subject": "Re: Quarterly plan", "received_ts": A_MOMENT + 60}
    )
    lister = FakeLister(thread=[a_header(), reply])
    result = await find(mail_tools(lister=lister), "mail_thread").handler({"message_id": 7})
    assert lister.thread_calls == [(7, "", "inbox")]
    assert result["content"][0]["text"] == (
        "id:7 inbox Sat 14 Nov 09:30 from Maya <maya@example.com>: Quarterly plan\n"
        "id:9 inbox Sat 14 Nov 09:31 from Maya <maya@example.com>: Re: Quarterly plan"
    )


async def test_mail_read_reads_the_message_alone_without_building_the_thread():
    lister = FakeLister(thread=[a_header(), a_header(), a_header()])
    result = await find(mail_tools(lister=lister), "mail_read").handler({"message_id": 7})
    assert lister.thread_calls == []
    assert "Thread" not in result["content"][0]["text"]


async def test_mail_thread_names_the_candidates_it_skipped():
    lister = FakeLister(thread=[a_header()], skipped=2)
    result = await find(mail_tools(lister=lister), "mail_thread").handler({"message_id": 7})
    assert result["content"][0]["text"].splitlines()[-1] == (
        "Skipped 2 messages whose headers failed to read."
    )
