import json

import pytest

from jarvis.mac.mail_app import FIND_DRAFT, OUTGOING, MailApp
from jarvis.mac.mail_editor import (
    ADD_MAILBOX,
    CHECK,
    CHECK_DRAFT,
    COPY,
    DELETE_DRAFT,
    DISCARD_DRAFT,
    DRAFT,
    FOCUS_BODY,
    IMPORT_MAILBOX,
    IS_TRASH,
    LIST_DRAFTS,
    MARK,
    MOVE,
    MOVE_MAILBOX,
    OPEN_DRAFT,
    OPEN_FORWARD,
    OPEN_REPLY,
    RENAME_MAILBOX,
    SAVE_ATTACHMENTS,
    SAVE_DRAFT,
    TRASH_NAMES,
    UNIQUE,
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
    assert line == ("Message 12: read, flagged, the green flag, cleared of junk, background red.")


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


async def test_open_draft_creates_a_message_without_a_body_in_a_window_in_front():
    runner = FakeRunner([json.dumps({"draft": 3, "subject": "Plans"})])
    draft = await editor(runner).open_draft(
        ["ann@example.com"],
        ["cc@example.com"],
        [],
        "Plans",
        sender="me@example.com",
        attachments=["/tmp/slides.pdf"],
        signature="Work",
    )
    assert runner.calls[0][:2] == (
        OPEN_DRAFT,
        (
            json.dumps(["ann@example.com"]),
            json.dumps(["cc@example.com"]),
            json.dumps([]),
            "Plans",
            "",
            "me@example.com",
            json.dumps(["/tmp/slides.pdf"]),
            "Work",
        ),
    )
    assert draft == 3


def test_open_draft_sets_no_body_through_content():
    assert "content:" not in OUTGOING
    assert "msg.content=" not in OPEN_DRAFT
    assert "visible:true" not in OUTGOING


async def test_open_reply_and_forward_answer_the_position_and_subject():
    runner = FakeRunner([json.dumps({"draft": 9, "subject": "Re: Plans"})])
    line = await editor(runner).open_reply(12, "work", "inbox", True)
    assert runner.calls[0][:2] == (OPEN_REPLY, ("work", "inbox", "12", "true"))
    assert line == "Opened the draft draft:9 «Re: Plans» in Mail's window in front."
    runner = FakeRunner([json.dumps({"draft": 10, "subject": "Fwd: Plans"})])
    await editor(runner).open_forward(12, "", "inbox", ["bo@example.com"])
    assert runner.calls[0][:2] == (
        OPEN_FORWARD,
        ("", "inbox", "12", json.dumps(["bo@example.com"])),
    )


def test_reply_and_forward_open_windows_without_a_body():
    for script in (OPEN_REPLY, OPEN_FORWARD):
        assert "openingWindow:true" in script
        assert "content" not in script
        assert "activate" not in script


async def test_check_draft_passes_the_position_and_subject():
    runner = FakeRunner(["ok"])
    await editor(runner).check_draft(4, "Plans")
    assert runner.calls[0][:2] == (CHECK_DRAFT, ("4", "Plans"))


async def test_focus_body_raises_the_window_titled_with_the_subject_and_checks_it_in_front():
    runner = FakeRunner(["ok"])
    await editor(runner).focus_body("Plans")
    assert runner.calls[0][:2] == (FOCUS_BODY, ("Plans",))
    assert "whose({name:a[0]})" in FOCUS_BODY
    assert "AXRaise" in FOCUS_BODY
    assert "front.name()!==a[0]" in FOCUS_BODY
    assert "message body" in FOCUS_BODY
    assert 'role==="AXButton"&&d==="Send"' in FOCUS_BODY
    assert 'if(!to)throw new Error("WRONG_COMPOSE_WINDOW")' in FOCUS_BODY


async def test_focus_body_refuses_when_the_window_in_front_has_another_title():
    runner = FakeRunner([OsaError("execution error: Error: WRONG_COMPOSE_WINDOW (-1728)")])
    with pytest.raises(ValueError, match="not «Plans»; nothing was pasted"):
        await editor(runner).focus_body("Plans")


async def test_focus_body_refuses_when_no_window_has_the_subject():
    runner = FakeRunner([OsaError("execution error: Error: NO_COMPOSE_WINDOW (-1728)")])
    with pytest.raises(ValueError, match="No Mail window is titled «Plans»"):
        await editor(runner).focus_body("Plans")


async def test_draft_actions_refuse_two_open_drafts_with_one_subject():
    runner = FakeRunner([OsaError("execution error: Error: TWO_DRAFTS (-1728)")])
    with pytest.raises(
        ValueError, match="Two open drafts are titled «Plans»; close or retitle one."
    ):
        await editor(runner).check_draft(4, "Plans")
    runner = FakeRunner([OsaError("execution error: Error: TWO_DRAFTS (-1728)")])
    with pytest.raises(ValueError, match="Two open drafts are titled «Plans»"):
        await editor(runner).save_draft(4, "Plans")


async def test_open_reply_and_forward_refuse_when_a_draft_with_its_subject_is_open():
    runner = FakeRunner([json.dumps({"twin": "Re: Plans", "draft": 2})])
    with pytest.raises(ValueError) as error:
        await editor(runner).open_reply(12, "work", "inbox", False)
    assert str(error.value) == "A draft titled «Re: Plans» is already open as draft:2."
    runner = FakeRunner([json.dumps({"twin": "Fwd: Plans", "draft": 5})])
    with pytest.raises(ValueError, match="A draft titled «Fwd: Plans» is already open as draft:5."):
        await editor(runner).open_forward(12, "", "inbox", ["bo@example.com"])
    assert "mail.delete(m)" in UNIQUE
    assert "at=i+1" in UNIQUE


async def test_open_draft_refuses_a_subject_an_open_draft_holds_before_creating_one():
    runner = FakeRunner([json.dumps({"twin": "Plans", "draft": 2})])
    with pytest.raises(ValueError, match="A draft titled «Plans» is already open as draft:2."):
        await editor(runner).open_draft(["ann@example.com"], [], [], "Plans")
    assert OPEN_DRAFT.index("twin(mail,a[3])") < OPEN_DRAFT.index("outgoing(mail,a,true)")


async def test_a_create_script_that_fails_runs_once_and_its_reply_names_no_draft():
    runner = FakeRunner([OsaError("execution error: Error: Mail is loading (-1719)")])
    with pytest.raises(ValueError, match="Mail did not confirm the new draft"):
        await editor(runner).open_draft(["ann@example.com"], [], [], "Plans")
    assert len(runner.calls) == 1
    assert runner.calls[0][0] == OPEN_DRAFT


async def test_a_reply_that_fails_after_its_window_opens_runs_once():
    runner = FakeRunner([OsaError("execution error: Error: boom (-1728)")])
    with pytest.raises(ValueError, match="mail_drafts lists what is open"):
        await editor(runner).open_reply(12, "work", "inbox", True)
    assert len(runner.calls) == 1


def test_new_draft_attachments_are_appended_without_a_paragraph_position():
    assert "paragraphs" not in OUTGOING
    assert "{at:" not in OUTGOING
    assert "msg.content.attachments.push(" in OUTGOING


async def test_discard_draft_refuses_a_saved_copy_with_another_subject():
    runner = FakeRunner([OsaError("execution error: Error: NOT_OWNED (-1728)")])
    with pytest.raises(ValueError, match="is not a copy of «Plans»; nothing was discarded."):
        await editor(runner).discard_draft(4, "Plans", 12)
    assert "saved.subject()!==a[1]" in DISCARD_DRAFT


async def test_draft_reads_the_body_from_a_saved_copy_and_keeps_the_window_open():
    runner = FakeRunner([json.dumps({"id": 31, "sender": "", "subject": "Plans", "body": "Hi."})])
    info = await editor(runner).draft(4, "Plans")
    assert runner.calls[0][:2] == (DRAFT, ("4", "Plans", ""))
    assert info["subject"] == "Plans"
    assert info["body"] == "Hi."
    assert "mail.save(m)" in DRAFT
    assert "copy.content()" in DRAFT
    assert "mail.delete(m)" not in DRAFT


async def test_draft_refuses_when_mail_gives_no_saved_copy_to_read():
    runner = FakeRunner([OsaError("execution error: Error: NO_SAVED_COPY (-1728)")])
    with pytest.raises(ValueError, match="no saved copy to read; nothing was sent"):
        await editor(runner).draft(4, "Plans")


async def test_draft_reads_the_copy_it_was_given_when_mail_saves_over_it():
    runner = FakeRunner([json.dumps({"id": 31, "sender": "", "subject": "Plans", "body": ""})])
    info = await editor(runner).draft(4, "Plans", 31)
    assert runner.calls[0][:2] == (DRAFT, ("4", "Plans", "31"))
    assert info["id"] == 31
    assert "s.id===parseInt(a[2])" in DRAFT


async def test_save_draft_answers_the_id_of_the_saved_copy():
    runner = FakeRunner([json.dumps({"id": 12, "open": False})])
    line = await editor(runner).save_draft(4, "Plans")
    assert runner.calls[0][:2] == (SAVE_DRAFT, ("4", "Plans"))
    assert line == "Saved the draft draft:4 «Plans» in Drafts as id:12; the draft is closed."


async def test_save_draft_keeps_the_draft_open_when_mail_confirms_no_copy():
    runner = FakeRunner([json.dumps({"id": None, "open": True})])
    line = await editor(runner).save_draft(4, "Plans")
    assert line == "Mail did not confirm a saved copy; the draft stays open."
    assert "if(fresh.length!==1)return JSON.stringify({id:null,open:true});" in SAVE_DRAFT


async def test_save_draft_names_the_open_draft_when_its_window_stays_open():
    runner = FakeRunner([json.dumps({"id": 12, "open": True})])
    line = await editor(runner).save_draft(4, "Plans")
    assert line == (
        "Saved the draft «Plans» in Drafts as id:12, but its window is still open: "
        "draft:4 «Plans» remains open."
    )
    assert "catch(e){return JSON.stringify({id:id,open:true})}" in SAVE_DRAFT.replace("\n", "")


async def test_discard_draft_passes_the_saved_copy_id_when_given():
    runner = FakeRunner([json.dumps({"open": False}), json.dumps({"open": False})])
    mail = editor(runner)
    assert await mail.discard_draft(4, "Plans") == (
        "Discarded the draft draft:4 «Plans»; the draft is closed."
    )
    line = await mail.discard_draft(4, "Plans", 12)
    assert runner.calls[0][:2] == (DISCARD_DRAFT, ("4", "Plans", ""))
    assert runner.calls[1][:2] == (DISCARD_DRAFT, ("4", "Plans", "12"))
    assert line == (
        "Discarded the draft draft:4 «Plans» and its saved copy id:12; the draft is closed."
    )


async def test_discard_draft_names_the_open_draft_when_only_the_copy_was_deleted():
    runner = FakeRunner([json.dumps({"open": True})])
    line = await editor(runner).discard_draft(4, "Plans", 12)
    assert line == (
        "Deleted the saved copy id:12, but its window is still open: draft:4 «Plans» remains open."
    )


async def test_delete_draft_deletes_the_saved_copy_by_id():
    runner = FakeRunner(["ok"])
    line = await editor(runner).delete_draft(12)
    assert runner.calls[0][:2] == (DELETE_DRAFT, ("12",))
    assert line == "Deleted the saved draft id:12."


async def test_drafts_returns_the_open_and_the_saved_drafts():
    listing = {"open": [{"draft": 1, "subject": "Plans"}], "saved": [{"id": 12}]}
    runner = FakeRunner([json.dumps(listing)])
    assert await editor(runner).drafts() == listing
    assert runner.calls[0][0] == LIST_DRAFTS


def test_drafts_are_addressed_by_position_and_subject_not_by_id():
    assert "byId" not in FIND_DRAFT
    assert "subs[i]!==subject" in FIND_DRAFT
    assert "TWO_DRAFTS" in FIND_DRAFT
    assert "mail.save(m);" in SAVE_DRAFT.replace("\n", "")
    assert "mail.delete(m)" in SAVE_DRAFT
    assert "mail.delete(m)" in DISCARD_DRAFT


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
        SAVE_ATTACHMENTS,
        ("work", "inbox", "12", json.dumps(expected)),
        None,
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
    await mail.import_mailbox("/Users/alex/old.mbox")
    assert runner.calls == [
        (RENAME_MAILBOX, ("work", "Old", "New"), None),
        (MOVE_MAILBOX, ("work", "New", "", "work", "Archive"), None),
        (IMPORT_MAILBOX, ("/Users/alex/old.mbox",), None),
    ]


async def test_add_mailbox_passes_the_account_and_name():
    runner = FakeRunner()
    line = await editor(runner).add_mailbox("work", "Receipts")
    assert runner.calls == [(ADD_MAILBOX, ("work", "Receipts"), None)]
    assert line == "Added the mailbox Receipts to work."
