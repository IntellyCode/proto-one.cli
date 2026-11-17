import datetime
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from jarvis.mac.mail_header import MailHeader
from jarvis.mac.mail_original import MailOriginal
from jarvis.mac.mail_search_result import MailSearchResult
from jarvis.mac.mail_tools import MailTools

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

    async def original(
        self, message_id: int, account: str = "", mailbox: str = "inbox"
    ) -> MailOriginal:
        """Returns one message to the owner and Bo, with one attachment."""
        return MailOriginal(
            message_id=message_id,
            account=account,
            mailbox=mailbox,
            sender="Maya <maya@example.com>",
            reply_to="",
            subject="Quarterly plan",
            date="Sat 14 Nov 2026 at 09:30",
            to=["Denis <denis@example.com>"],
            cc=["Bo <bo@example.com>"],
            content="Here is the plan.\nThursday?",
            attachments=["plan.pdf"],
            account_address="denis@example.com",
        )

    async def addresses(self) -> set[str]:
        """Returns the owner's address."""
        return {"denis@example.com"}

    async def header(
        self, message_id: str, account: str = "", mailbox: str = "inbox"
    ) -> MailHeader:
        """Records the call and returns the scripted header, addressed as asked."""
        self.header_calls.append((message_id, account, mailbox))
        return self._header.model_copy(update={"account": account, "mailbox": mailbox})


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
        self.add_calls: list[tuple[str, str]] = []
        self.mailbox_calls: list[tuple[str, ...]] = []
        self.draft_calls: list[tuple[Any, ...]] = []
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

    async def reply_draft(self, *args: Any) -> tuple[int, str]:
        """Records the reply draft and returns its id and a line."""
        self.draft_calls.append(("reply", *args))
        return 9, "The draft draft:9 is open in Mail."

    async def forward_draft(self, *args: Any) -> tuple[int, str]:
        """Records the forward draft and returns its id and a line."""
        self.draft_calls.append(("forward", *args))
        return 10, "The draft draft:10 is open in Mail."

    async def edit_draft(self, *args: Any) -> str:
        """Records the draft change and returns a line."""
        self.draft_calls.append(("edit", *args))
        return "The draft draft:4 is open in Mail."

    async def draft(self, draft_id: int) -> dict[str, Any]:
        """Returns one open draft with an attachment."""
        return {
            "id": draft_id,
            "sender": "maya@work.example",
            "subject": "Slides",
            "body": self.draft_body,
            "to": ["anna@example.com"],
            "cc": [],
            "bcc": [],
            "attachments": 1,
        }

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

    async def compose(
        self,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        body: str,
        sender: str = "",
        attachments: list[str] | None = None,
        signature: str = "",
        save: bool = False,
    ) -> tuple[int, str]:
        """Records the draft and returns its id and a line naming it."""
        self.compose_calls.append(
            (to, cc, bcc, subject, body, sender, attachments or [], signature)
        )
        return 4, (
            f"The draft «{subject}» to {', '.join(to)} is open in Mail "
            "for the owner to read and send."
        )

    async def drafts(self) -> list[dict[str, Any]]:
        """Returns one open draft."""
        return [{"id": 7, "subject": "Test", "to": ["anna@example.com"]}]

    async def discard(self, draft_id: int) -> str:
        """Records the discard and returns a line naming the draft."""
        self.discarded = draft_id
        return f"Discarded the draft draft:{draft_id}."

    async def check(self, account: str = "", sync: bool = False) -> str:
        """Records the call and returns a line saying Mail is checking."""
        self.check_calls.append((account, sync))
        return "Mail is checking for new mail."

    async def add_mailbox(self, account: str, name: str) -> str:
        """Records the call and returns a line naming the mailbox."""
        self.add_calls.append((account, name))
        return f"Added the mailbox {name} to {account}."


class FakeSender:
    """Stand-in for `MailSender` that records every send, reply, forward and delete."""

    def __init__(self):
        self.send_calls: list[
            tuple[list[str], list[str], list[str], str, str, str, list[str], str]
        ] = []
        self.trash_calls: list[tuple[int, str, str]] = []
        self.delete_calls: list[tuple[str, str]] = []
        self.redirect_calls: list[tuple[int, str, str, list[str]]] = []
        self.sent_drafts: list[int] = []
        self.reply_calls: list[tuple[int, str, str, str, bool]] = []
        self.forward_calls: list[tuple[int, str, str, list[str], str, list[str]]] = []

    async def reply(
        self, message_id: int, account: str, mailbox: str, text: str, reply_all: bool
    ) -> str:
        """Records the reply and returns a line naming the message."""
        self.reply_calls.append((message_id, account, mailbox, text, reply_all))
        return f"Replied to message {message_id}."

    async def forward(
        self,
        message_id: int,
        account: str,
        mailbox: str,
        to: list[str],
        text: str,
        attachments: list[str],
    ) -> str:
        """Records the forward and returns a line naming the recipients."""
        self.forward_calls.append((message_id, account, mailbox, to, text, attachments))
        return f"Forwarded message {message_id} to {', '.join(to)}."

    async def redirect(self, message_id: int, account: str, mailbox: str, to: list[str]) -> str:
        """Records the redirect and returns a line naming the recipients."""
        self.redirect_calls.append((message_id, account, mailbox, to))
        return f"Redirected message {message_id} to {', '.join(to)}."

    async def send_draft(self, draft_id: int) -> str:
        """Records the draft sent and returns a line naming it."""
        self.sent_drafts.append(draft_id)
        return f"Sent the draft draft:{draft_id}."

    async def send(
        self,
        to: list[str],
        cc: list[str],
        bcc: list[str],
        subject: str,
        body: str,
        sender: str = "",
        attachments: list[str] | None = None,
        signature: str = "",
    ) -> str:
        """Records the message and returns a line naming its recipients."""
        self.send_calls.append(
            (to, cc, bcc, subject, body, sender, attachments or [], signature)
        )
        return f"sent to {', '.join(to)}"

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

    def __call__(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Records the read-back and the run and returns an action id."""
        self.readbacks.append(readback)
        self.runs.append(run)
        return "A-1"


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
    editor: FakeEditor | None = None,
    sender: FakeSender | None = None,
    stage: FakeStage | None = None,
    readable: Callable[[str], Awaitable[str | None]] | None = None,
    writable: Callable[[str], Awaitable[str | None]] | None = None,
) -> MailTools:
    return MailTools(
        reader or FakeReader(),
        editor or FakeEditor(),
        sender or FakeSender(),
        stage or FakeStage(),
        "Denis",
        datetime.datetime.fromtimestamp,
        readable or FakeReadable(),
        writable or FakeReadable(),
        lambda: "task-1",
    )


def find(tools: MailTools, name: str):
    return next(definition for definition in tools.tools() if definition.name == name)


def staged_line(readback: str) -> str:
    return (
        f"Staged as A-1. The gate reads this back to Denis in its turn, one staged action at a "
        f"time: «{readback}». Finish the parts of the task that stand without his answer, then "
        "end your turn and name the open action in `detail`. A message follows with `A-1 done: "
        "...`, `A-1 failed: ...`, `A-1 dropped: ...` or `A-1 expired: ...`."
    )


def _addressed(headers: list[MailHeader], account: str, mailbox: str) -> list[MailHeader]:
    return [
        header.model_copy(update={"account": account, "mailbox": mailbox})
        for header in headers
    ]


def test_tools_returns_every_mail_tool():
    names = [definition.name for definition in mail_tools().tools()]
    assert names == [
        "mail_accounts",
        "mail_unread",
        "mail_search",
        "mail_read",
        "mail_mark",
        "mail_move",
        "mail_copy",
        "mail_check",
        "mail_mailbox_add",
        "mail_delete",
        "mail_mailbox_delete",
        "mail_send",
        "mail_compose",
        "mail_drafts",
        "mail_discard",
        "mail_reply_send",
        "mail_forward",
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


async def test_a_move_to_a_german_trash_stages_as_a_delete():
    editor = FakeEditor(trash={("iCloud", "Papierkorb")})
    sender = FakeSender()
    stage = FakeStage()
    await find(
        mail_tools(editor=editor, sender=sender, stage=stage), "mail_move"
    ).handler({"message_id": 7, "to_account": "iCloud", "to_mailbox": "Papierkorb"})
    assert len(stage.readbacks) == 1
    assert stage.readbacks[0].startswith("Move «")
    assert editor.move_calls == []
    assert await stage.runs[0]() == "Moved message 7 to the Trash."
    assert sender.trash_calls == [(7, "", "inbox")]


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


async def test_mail_send_stages_the_whole_message_and_runs_it_on_the_run(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    slides = base / "slides.pdf"
    slides.write_text("pdf")
    sender = FakeSender()
    stage = FakeStage()
    result = await find(mail_tools(sender=sender, stage=stage), "mail_send").handler(
        {
            "to": ["anna@example.com"],
            "cc": ["bo@example.com"],
            "bcc": [],
            "subject": "Slides",
            "body": "Here they are.",
            "from": "maya@work.example",
            "attachments": [str(slides)],
        }
    )
    readback = (
        "Send from maya@work.example to anna@example.com; cc bo@example.com; bcc none; "
        "subject «Slides»; body «Here they are.»; attachments slides.pdf."
    )
    assert stage.readbacks == [readback]
    assert sender.send_calls == []
    assert result["content"][0]["text"] == staged_line(readback)
    assert await stage.runs[0]() == "sent to anna@example.com"
    assert sender.send_calls == [
        (
            ["anna@example.com"],
            ["bo@example.com"],
            [],
            "Slides",
            "Here they are.",
            "maya@work.example",
            [str(slides)],
            "",
        )
    ]


async def test_an_attachment_outside_the_read_rules_is_refused():
    readable = FakeReadable(
        reasons={
            "/Users/denis/.ssh/id_rsa": (
                "/Users/denis/.ssh/id_rsa lies in a folder or file closed to every session"
            )
        }
    )
    stage = FakeStage()
    result = await find(mail_tools(readable=readable, stage=stage), "mail_send").handler(
        {
            "to": ["anna@example.com"],
            "subject": "Key",
            "body": "Here it is.",
            "attachments": ["/Users/denis/.ssh/id_rsa"],
        }
    )
    assert result["content"][0]["text"] == (
        "Mail attachments come from the task's readable folders: "
        "/Users/denis/.ssh/id_rsa lies in a folder or file closed to every session."
    )
    assert stage.readbacks == []


async def test_mail_send_refuses_a_folder(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    (base / "docs").mkdir()
    stage = FakeStage()
    result = await find(mail_tools(stage=stage), "mail_send").handler(
        {
            "to": ["anna@example.com"],
            "subject": "Slides",
            "body": "Here they are.",
            "attachments": [str(base / "docs")],
        }
    )
    assert result["content"][0]["text"] == (
        f"Mail attaches single files; {base / 'docs'} is a folder or missing."
    )
    assert stage.readbacks == []


async def test_mail_send_refuses_a_relative_attachment_path():
    stage = FakeStage()
    result = await find(mail_tools(stage=stage), "mail_send").handler(
        {
            "to": ["anna@example.com"],
            "subject": "Notes",
            "body": "Here they are.",
            "attachments": ["notes.pdf"],
        }
    )
    assert result["content"][0]["text"] == (
        "Give notes.pdf as an absolute path starting with /."
    )
    assert stage.readbacks == []


async def test_mail_compose_calls_the_editor_with_the_fields(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    slides = base / "slides.pdf"
    slides.write_text("pdf")
    editor = FakeEditor()
    result = await find(mail_tools(editor=editor), "mail_compose").handler(
        {
            "to": ["anna@example.com"],
            "cc": ["bo@example.com"],
            "subject": "Slides",
            "body": "Here they are.",
            "from": "maya@work.example",
            "attachments": [str(slides)],
            "signature": "Work",
        }
    )
    assert editor.compose_calls == [
        (
            ["anna@example.com"],
            ["bo@example.com"],
            [],
            "Slides",
            "Here they are.",
            "maya@work.example",
            [str(slides)],
            "Work",
        )
    ]
    assert "open in Mail" in result["content"][0]["text"]


async def test_mail_reply_send_stages_mails_reply_with_the_quoted_original():
    reader = FakeReader()
    sender = FakeSender()
    stage = FakeStage()
    result = await find(
        mail_tools(reader=reader, sender=sender, stage=stage), "mail_reply_send"
    ).handler({"message_id": 7, "body": "Yes, Friday works."})
    readback = (
        "Reply from denis@example.com to Maya <maya@example.com>; cc none; subject «Re: Quarterly "
        "plan»; body «Yes, Friday works.», then the quoted original from Maya "
        "<maya@example.com>, Sat 14 Nov 2026 at 09:30; attachments none."
    )
    assert stage.readbacks == [readback]
    assert result["content"][0]["text"] == staged_line(readback)
    assert sender.reply_calls == []
    assert await stage.runs[0]() == "Replied to message 7."
    assert sender.reply_calls == [
        (
            7,
            "",
            "inbox",
            "Yes, Friday works.\n\nOn Sat 14 Nov 2026 at 09:30, Maya <maya@example.com> "
            "wrote:\n> Here is the plan.\n> Thursday?",
            False,
        )
    ]


async def test_a_reply_all_copies_the_other_recipients_and_leaves_out_the_owner():
    stage = FakeStage()
    await find(mail_tools(stage=stage), "mail_reply_send").handler(
        {"message_id": 7, "body": "Noted.", "reply_all": True}
    )
    assert "to Maya <maya@example.com>; cc Bo <bo@example.com>;" in stage.readbacks[0]


async def test_mail_forward_sends_the_original_with_its_attachments_from_a_temporary_folder():
    editor = FakeEditor()
    sender = FakeSender()
    stage = FakeStage()
    await find(
        mail_tools(editor=editor, sender=sender, stage=stage), "mail_forward"
    ).handler({"message_id": 7, "to": ["anna@example.com"], "body": "See below."})
    assert stage.readbacks == [
        "Forward from denis@example.com to anna@example.com; subject «Fwd: Quarterly plan»; body "
        "«See below.», then the forwarded message from Maya <maya@example.com>, Sat 14 Nov "
        "2026 at 09:30; attachments plan.pdf."
    ]
    await stage.runs[0]()
    folder = editor.saved[0][3]
    message_id, _, _, to, body, files = sender.forward_calls[0]
    assert (message_id, to, files) == (7, ["anna@example.com"], [f"{folder}/report.pdf"])
    assert body.startswith("See below.\n\n---------- Forwarded message ----------\n")
    assert body.endswith("Here is the plan.\nThursday?")
    assert not os.path.exists(folder)


async def test_mail_delete_stages_the_message_and_trashes_it_on_the_run():
    reader = FakeReader(header=a_header())
    sender = FakeSender()
    stage = FakeStage()
    result = await find(
        mail_tools(reader=reader, sender=sender, stage=stage), "mail_delete"
    ).handler({"message_id": 7})
    readback = (
        "Move «Quarterly plan» from Maya <maya@example.com>, Sat 14 Nov 09:30, "
        "in inbox, to the Trash."
    )
    assert reader.header_calls == [("7", "", "inbox")]
    assert stage.readbacks == [readback]
    assert sender.trash_calls == []
    assert result["content"][0]["text"] == staged_line(readback)
    assert await stage.runs[0]() == "Moved message 7 to the Trash."
    assert sender.trash_calls == [(7, "", "inbox")]


async def test_mail_mailbox_delete_stages_the_mailbox():
    sender = FakeSender()
    stage = FakeStage()
    result = await find(
        mail_tools(sender=sender, stage=stage), "mail_mailbox_delete"
    ).handler({"account": "work", "name": "Later"})
    readback = "Delete the mailbox Later in the account work."
    assert stage.readbacks == [readback]
    assert sender.delete_calls == []
    assert result["content"][0]["text"] == staged_line(readback)
    assert await stage.runs[0]() == "Deleted the mailbox Later from work."
    assert sender.delete_calls == [("work", "Later")]


async def test_mail_discard_stages_the_open_draft_and_closes_it_on_the_run():
    editor = FakeEditor()
    stage = FakeStage()
    result = await find(mail_tools(editor=editor, stage=stage), "mail_discard").handler(
        {"draft_id": 7}
    )
    readback = "Discard the unsaved draft draft:7 «Test» to anna@example.com."
    assert result["content"][0]["text"] == staged_line(readback)
    assert not hasattr(editor, "discarded")
    assert await stage.runs[0]() == "Discarded the draft draft:7."
    assert editor.discarded == 7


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
        f"Attachments are saved into the task's write folders: {folder} lies outside the "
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


async def test_mail_compose_opens_reply_forward_and_changed_drafts():
    editor = FakeEditor()
    compose = find(mail_tools(editor=editor), "mail_compose")
    await compose.handler({"reply_to": 7, "reply_all": True, "save": True})
    await compose.handler({"forward_of": 7, "to": ["bo@example.com"]})
    await compose.handler({"draft_id": 9, "subject": "New", "cc": []})
    refused = await compose.handler({"subject": "Only"})
    assert editor.draft_calls == [
        ("reply", 7, "", "inbox", True, True),
        ("forward", 7, "", "inbox", ["bo@example.com"], False),
        ("edit", 9, {"subject": "New", "cc": []}, [], False),
    ]
    assert refused["content"][0]["text"].startswith("A new draft takes to, body;")


async def test_mail_send_of_an_open_draft_stages_its_own_read_back():
    sender = FakeSender()
    stage = FakeStage()
    result = await find(mail_tools(sender=sender, stage=stage), "mail_send").handler(
        {"draft_id": 4}
    )
    readback = (
        "Send the open draft draft:4 from maya@work.example to anna@example.com; cc none; "
        "bcc none; subject «Slides»; body «Here.»; 1 attached files."
    )
    assert result["content"][0]["text"] == staged_line(readback)
    assert sender.sent_drafts == []
    assert await stage.runs[0]() == "Sent the draft draft:4."
    assert sender.sent_drafts == [4]


async def test_mail_forward_with_redirect_stages_a_redirect():
    sender = FakeSender()
    stage = FakeStage()
    await find(mail_tools(sender=sender, stage=stage), "mail_forward").handler(
        {"message_id": 7, "to": ["bo@example.com"], "redirect": True}
    )
    assert stage.readbacks == [
        "Redirect from the account that received it to bo@example.com «Quarterly plan» from "
        "Maya <maya@example.com>; the message keeps its original sender."
    ]
    assert await stage.runs[0]() == "Redirected message 7 to bo@example.com."
    assert sender.forward_calls == []
    assert sender.redirect_calls == [(7, "", "inbox", ["bo@example.com"])]


async def test_changing_a_draft_this_task_did_not_open_stages():
    editor = FakeEditor()
    stage = FakeStage()
    await find(mail_tools(editor=editor, stage=stage), "mail_compose").handler(
        {"draft_id": 4, "body": "Rewritten."}
    )
    assert stage.readbacks == [
        "Change the open draft draft:4 «Slides» to anna@example.com: body to Rewritten.."
    ]
    assert editor.draft_calls == []
    await stage.runs[0]()
    assert editor.draft_calls == [("edit", 4, {"body": "Rewritten."}, [], False)]


async def test_a_draft_with_an_unreadable_body_reads_back_the_window_and_the_quote():
    stage = FakeStage()
    await find(
        mail_tools(editor=FakeEditor(draft_body=""), stage=stage), "mail_send"
    ).handler({"draft_id": 9})
    assert "body «" not in stage.readbacks[0]
    assert "the text is whatever the draft window shows, with Mail's quoted original" in (
        stage.readbacks[0]
    )
