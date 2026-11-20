import json

import pytest

from jarvis.mac.mail_app import MailApp
from jarvis.mac.mail_editor import (
    ADD_MAILBOX,
    CHECK,
    COMPOSE,
    COPY,
    DRAFT,
    EDIT_DRAFT,
    FOCUS_BODY,
    FORWARD_DRAFT,
    HIDE_SAVE,
    IMPORT_MAILBOX,
    IS_TRASH,
    MARK,
    MOVE,
    MOVE_MAILBOX,
    RENAME_MAILBOX,
    REPLY_DRAFT,
    SAVE_ATTACHMENTS,
    TRASH_NAMES,
    MailEditor,
)
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted answers and records every call."""

    def __init__(self, outputs: list[str | Exception] | None = None):
        self._outputs = list(outputs or [])
        self.calls: list[tuple[str, tuple[str, ...], float | None]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Returns the next scripted answer, raising it when it is an exception."""
        self.calls.append((script, args, timeout_s))
        if not self._outputs:
            return ""
        value = self._outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class FakeLauncher:
    """Stand-in for `AppLauncher` that records each app it is asked to start."""

    def __init__(self, starts: bool = True):
        self._starts = starts
        self.ensured: list[str] = []

    async def ensure(self, bundle_id: str) -> bool:
        """Records the bundle and returns the scripted answer."""
        self.ensured.append(bundle_id)
        return self._starts


class FakeKeeper:
    """Stand-in for `FocusKeeper` that answers a set front app and records restores."""

    def __init__(self, before: tuple[int, str] | None = (1, "com.apple.Terminal")):
        self.before = before
        self.restored: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        """Returns the set front app."""
        return self.before

    async def restore(self, before, app_bundle) -> bool:
        """Records the restore and reports it done."""
        self.restored.append((before, app_bundle))
        return True


def editor(
    runner: FakeRunner,
    launcher: FakeLauncher | None = None,
    keeper: FakeKeeper | None = None,
) -> MailEditor:
    """Builds a `MailEditor` over a `MailApp`, a keeper and the fakes."""
    return MailEditor(
        MailApp(runner, launcher or FakeLauncher(), 480.0, 0.01), keeper or FakeKeeper()
    )


async def test_mark_sets_every_state_given():
    runner = FakeRunner()
    line = await editor(runner).mark(
        12, "work", "inbox", read=True, flagged=True, flag_color="green", junk=False, color="red"
    )
    assert runner.calls == [
        (MARK, ("work", "inbox", "12", "true", "true", "3", "false", "red"), None)
    ]
    assert line == (
        "Message 12: read, flagged, the green flag, cleared of junk, background red."
    )


async def test_move_passes_the_destination():
    runner = FakeRunner()
    line = await editor(runner).move(12, "work", "inbox", "work", "Archive")
    assert runner.calls == [(MOVE, ("work", "inbox", "12", "work", "Archive"), None)]
    assert line == "Moved message 12 to work/Archive."


async def test_is_trash_runs_the_identity_script():
    runner = FakeRunner(["true"])
    assert await editor(runner).is_trash("Gmail", "Papierkorb") is True
    assert runner.calls == [
        (
            IS_TRASH,
            (
                "Gmail",
                "Papierkorb",
                "",
                "Gmail",
                "Papierkorb",
                json.dumps(sorted(TRASH_NAMES)),
            ),
            None,
        )
    ]


async def test_is_trash_raises_for_a_missing_destination():
    missing = OsaError("execution error: Error: NO_TO_MAILBOX (-1728)")
    runner = FakeRunner([missing])
    with pytest.raises(ValueError, match="Papierkorb"):
        await editor(runner).is_trash("Gmail", "Papierkorb")


async def test_copy_runs_the_copy_script_with_the_destination():
    runner = FakeRunner()
    line = await editor(runner).copy(7, "", "inbox", "Work", "Projects")
    assert runner.calls == [(COPY, ("", "inbox", "7", "Work", "Projects"), None)]
    assert line == "Copied message 7 to Work/Projects."


def a_draft(draft_id: int = 4, subject: str = "Plans") -> str:
    """Returns the JSON one `DRAFT` script answers with."""
    return json.dumps(
        {
            "id": draft_id,
            "sender": "",
            "subject": subject,
            "body": "See attached.",
            "to": ["ann@example.com"],
            "cc": [],
            "bcc": [],
            "attachments": 0,
        }
    )


async def test_compose_saves_a_hidden_draft_and_returns_the_front():
    runner = FakeRunner(["4", a_draft()])
    keeper = FakeKeeper()
    draft_id, line = await editor(runner, keeper=keeper).compose(
        ["ann@example.com"],
        ["cc@example.com"],
        [],
        "Plans",
        "See attached.",
        sender="me@example.com",
        attachments=["/tmp/slides.pdf"],
        signature="Work",
    )
    assert runner.calls == [
        (
            COMPOSE,
            (
                json.dumps(["ann@example.com"]),
                json.dumps(["cc@example.com"]),
                json.dumps([]),
                "Plans",
                "See attached.",
                "me@example.com",
                json.dumps(["/tmp/slides.pdf"]),
                "Work",
            ),
            None,
        ),
        (DRAFT, ("4",), None),
    ]
    assert keeper.restored == [((1, "com.apple.Terminal"), "com.apple.mail")]
    assert draft_id == 4
    assert line == (
        "The draft draft:4 «Plans» to ann@example.com is saved in Drafts for the owner to "
        "open, finish and send."
    )


def test_compose_and_edit_save_the_draft_and_leave_the_front_alone():
    assert "outgoing(mail,a,false)" in COMPOSE
    assert "mail.save(msg)" in COMPOSE
    assert "mail.save(m)" in EDIT_DRAFT
    for script in (COMPOSE, EDIT_DRAFT, REPLY_DRAFT, FORWARD_DRAFT):
        assert "activate" not in script


async def test_a_reply_window_stays_up_until_finished_and_the_front_returns():
    runner = FakeRunner(["9", a_draft(9, "Re: Plans"), "ok"])
    keeper = FakeKeeper()
    mail = editor(runner, keeper=keeper)
    draft_id, line = await mail.reply_draft(12, "work", "inbox", True)
    assert draft_id == 9
    assert keeper.restored == []
    assert "draft:9 «Re: Plans»" in line
    await mail.finish_window(9)
    assert [call[:2] for call in runner.calls] == [
        (REPLY_DRAFT, ("work", "inbox", "12", "true")),
        (DRAFT, ("9",)),
        (HIDE_SAVE, ("9",)),
    ]
    assert keeper.restored == [((1, "com.apple.Terminal"), "com.apple.mail")]


def test_hide_save_saves_the_draft_then_hides_its_window():
    assert "mail.save(m);m.visible=false" in HIDE_SAVE


async def test_a_forward_draft_passes_the_recipients_as_json():
    runner = FakeRunner(["9", a_draft(9, "Fwd: Plans")])
    await editor(runner).forward_draft(12, "", "inbox", ["bo@example.com"])
    assert runner.calls[0][:2] == (
        FORWARD_DRAFT, ("", "inbox", "12", json.dumps(["bo@example.com"]))
    )


async def test_focus_body_asks_system_events_for_the_message_body_of_the_front_window():
    runner = FakeRunner(["ok"])
    await editor(runner).focus_body()
    assert runner.calls[0][0] == FOCUS_BODY
    assert "message body" in FOCUS_BODY
    assert "AXFocusedWindow" in FOCUS_BODY


def test_reply_and_forward_drafts_open_a_window_and_leave_the_content_alone():
    for script in (REPLY_DRAFT, FORWARD_DRAFT):
        assert "openingWindow:true" in script
        assert "content" not in script


async def test_edit_draft_passes_the_changed_fields_and_new_files():
    runner = FakeRunner(["ok", a_draft()])
    await editor(runner).edit_draft(4, {"subject": "New", "cc": []}, ["/tmp/a.pdf"])
    assert runner.calls[0] == (
        EDIT_DRAFT, ("4", json.dumps({"subject": "New", "cc": []}), json.dumps(["/tmp/a.pdf"])),
        None,
    )


async def test_save_attachments_keeps_names_and_numbers_a_taken_one(tmp_path):
    (tmp_path / "report.pdf").write_text("old")
    runner = FakeRunner([json.dumps(["report.pdf", "../notes.txt", "report.pdf"])])
    paths = await editor(runner).save_attachments(12, "work", "inbox", str(tmp_path))
    expected = [
        str(tmp_path / "report 2.pdf"),
        str(tmp_path / "notes.txt"),
        str(tmp_path / "report 3.pdf"),
    ]
    assert paths == expected
    assert runner.calls[1] == (
        SAVE_ATTACHMENTS, ("work", "inbox", "12", json.dumps(expected)), None
    )
    assert (tmp_path / "report.pdf").read_text() == "old"


async def test_check_asks_for_new_mail():
    runner = FakeRunner()
    line = await editor(runner).check()
    assert runner.calls == [(CHECK, ("", "false"), None)]
    assert line == "Mail is checking every account for new mail."


async def test_check_synchronizes_one_account():
    runner = FakeRunner()
    line = await editor(runner).check("iCloud", sync=True)
    assert runner.calls == [(CHECK, ("iCloud", "true"), None)]
    assert line == "Mail is synchronizing iCloud with its server."


async def test_mailbox_rename_move_and_import_pass_their_arguments():
    runner = FakeRunner()
    mail = editor(runner)
    await mail.rename_mailbox("work", "Old", "New")
    await mail.move_mailbox("work", "New", "work", "Archive")
    await mail.import_mailbox("/Users/denis/old.mbox")
    assert runner.calls == [
        (RENAME_MAILBOX, ("work", "Old", "New"), None),
        (MOVE_MAILBOX, ("work", "New", "", "work", "Archive"), None),
        (IMPORT_MAILBOX, ("/Users/denis/old.mbox",), None),
    ]


async def test_add_mailbox_passes_the_account_and_name():
    runner = FakeRunner()
    line = await editor(runner).add_mailbox("work", "Receipts")
    assert runner.calls == [(ADD_MAILBOX, ("work", "Receipts"), None)]
    assert line == "Added the mailbox Receipts to work."
