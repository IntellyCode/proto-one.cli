import json

import pytest

from jarvis.mac.focus_keeper import RAISE
from jarvis.mac.mail.draft_args import NewDraft
from jarvis.mac.mail.mail_drafts import (
    CHECK_DRAFT,
    DELETE_DRAFT,
    DISCARD_DRAFT,
    DRAFT,
    FIND_DRAFT,
    FOCUS_BODY,
    LIST_DRAFTS,
    OPEN_DRAFT,
    OPEN_FORWARD,
    OPEN_REPLY,
    OUTGOING,
    SAVE_DRAFT,
    SEND_DRAFT,
    UNIQUE,
    MailDrafts,
)
from jarvis.mac.osa_error import OsaError
from tests.mac.script_fake import ScriptedMac, mail_app


def drafts(*outputs: str | BaseException) -> tuple[MailDrafts, ScriptedMac]:
    """Returns `MailDrafts` over a scripted Mac that answers its scripts with `outputs`."""
    app, mac = mail_app(*outputs)
    return MailDrafts(app), mac


NEW = NewDraft(to=["ann@example.com"], subject="Plans")


async def test_open_draft_creates_a_message_without_a_body_in_a_window_in_front():
    mail, mac = drafts(json.dumps({"draft": 3, "subject": "Plans"}))
    draft = await mail.open_draft(
        NewDraft.model_validate(
            {
                "to": ["ann@example.com"],
                "cc": ["cc@example.com"],
                "subject": "Plans",
                "from": "me@example.com",
                "signature": "Work",
            }
        ),
        ["/tmp/slides.pdf"],
    )
    assert mac.scripts[0] == (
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
    mail, mac = drafts(json.dumps({"draft": 9, "subject": "Re: Plans"}))
    line = await mail.open_reply(12, "work", "inbox", True)
    assert mac.scripts[0] == (OPEN_REPLY, ("work", "inbox", "12", "true"))
    assert line == "Opened the draft draft:9 «Re: Plans» in Mail's window in front."
    mail, mac = drafts(json.dumps({"draft": 10, "subject": "Fwd: Plans"}))
    await mail.open_forward(12, "", "inbox", ["bo@example.com"])
    assert mac.scripts[0] == (
        OPEN_FORWARD,
        ("", "inbox", "12", json.dumps(["bo@example.com"])),
    )


def test_reply_and_forward_open_windows_without_a_body():
    for script in (OPEN_REPLY, OPEN_FORWARD):
        assert "openingWindow:true" in script
        assert "content" not in script
        assert "activate" not in script


async def test_check_draft_passes_the_position_and_subject():
    mail, mac = drafts("ok")
    await mail.check_draft(4, "Plans")
    assert mac.scripts[0] == (CHECK_DRAFT, ("4", "Plans"))


async def test_focus_body_raises_the_window_titled_with_the_subject_and_checks_it_in_front():
    mail, mac = drafts("ok")
    await mail.focus_body("Plans")
    assert mac.scripts[0] == (FOCUS_BODY, ("Plans",))
    assert "whose({name:a[0]})" in FOCUS_BODY
    assert "AXRaise" in FOCUS_BODY
    assert "front.name()!==a[0]" in FOCUS_BODY
    assert "message body" in FOCUS_BODY
    assert 'role==="AXButton"&&d==="Send"' in FOCUS_BODY
    assert "if(!to)throw" in FOCUS_BODY


async def test_open_reply_and_forward_refuse_when_a_draft_with_its_subject_is_open():
    mail, mac = drafts(json.dumps({"twin": "Re: Plans", "draft": 2}))
    with pytest.raises(ValueError) as error:
        await mail.open_reply(12, "work", "inbox", False)
    assert str(error.value) == "A draft titled «Re: Plans» is already open as draft:2."
    mail, mac = drafts(json.dumps({"twin": "Fwd: Plans", "draft": 5}))
    with pytest.raises(ValueError, match="A draft titled «Fwd: Plans» is already open as draft:5."):
        await mail.open_forward(12, "", "inbox", ["bo@example.com"])
    assert "mail.delete(m)" in UNIQUE
    assert "at=i+1" in UNIQUE


async def test_open_draft_refuses_a_subject_an_open_draft_holds_before_creating_one():
    mail, mac = drafts(json.dumps({"twin": "Plans", "draft": 2}))
    with pytest.raises(ValueError, match="A draft titled «Plans» is already open as draft:2."):
        await mail.open_draft(NEW, [])
    assert OPEN_DRAFT.index("twin(mail,a[3])") < OPEN_DRAFT.index("outgoing(mail,a,true)")


async def test_a_create_script_that_fails_runs_once_and_its_reply_names_no_draft():
    mail, mac = drafts(OsaError("execution error: Error: Mail is loading (-1719)"))
    with pytest.raises(ValueError, match="Mail did not confirm the new draft"):
        await mail.open_draft(NEW, [])
    assert len(mac.scripts) == 1
    assert mac.scripts[0][0] == OPEN_DRAFT


async def test_a_reply_that_fails_after_its_window_opens_runs_once():
    mail, mac = drafts(OsaError("execution error: Error: boom (-1728)"))
    with pytest.raises(ValueError, match="mail_drafts lists what is open"):
        await mail.open_reply(12, "work", "inbox", True)
    assert len(mac.scripts) == 1


def test_new_draft_attachments_are_appended_without_a_paragraph_position():
    assert "paragraphs" not in OUTGOING
    assert "{at:" not in OUTGOING
    assert "msg.content.attachments.push(" in OUTGOING


async def test_draft_reads_the_body_from_a_saved_copy_and_keeps_the_window_open():
    mail, mac = drafts(json.dumps({"id": 31, "sender": "", "subject": "Plans", "body": "Hi."}))
    info = await mail.draft(4, "Plans")
    assert mac.scripts[0] == (DRAFT, ("4", "Plans", ""))
    assert info["subject"] == "Plans"
    assert info["body"] == "Hi."
    assert "mail.save(m)" in DRAFT
    assert "copy.content()" in DRAFT
    assert "mail.delete(m)" not in DRAFT


async def test_draft_reads_the_copy_it_was_given_when_mail_saves_over_it():
    mail, mac = drafts(json.dumps({"id": 31, "sender": "", "subject": "Plans", "body": ""}))
    info = await mail.draft(4, "Plans", 31)
    assert mac.scripts[0] == (DRAFT, ("4", "Plans", "31"))
    assert info["id"] == 31
    assert "s.id===parseInt(a[2])" in DRAFT


async def test_save_draft_answers_the_id_of_the_saved_copy():
    mail, mac = drafts(json.dumps({"id": 12, "open": False}))
    line = await mail.save_draft(4, "Plans")
    assert mac.scripts[0] == (SAVE_DRAFT, ("4", "Plans"))
    assert line == "Saved the draft draft:4 «Plans» in Drafts as id:12; the draft is closed."


async def test_save_draft_keeps_the_draft_open_when_mail_confirms_no_copy():
    mail, mac = drafts(json.dumps({"id": None, "open": True}))
    line = await mail.save_draft(4, "Plans")
    assert line == "Mail did not confirm a saved copy; the draft stays open."
    assert "if(fresh.length!==1)return JSON.stringify({id:null,open:true});" in SAVE_DRAFT


async def test_save_draft_names_the_open_draft_when_its_window_stays_open():
    mail, mac = drafts(json.dumps({"id": 12, "open": True}))
    line = await mail.save_draft(4, "Plans")
    assert line == (
        "Saved the draft «Plans» in Drafts as id:12, but its window is still open: "
        "draft:4 «Plans» remains open."
    )
    assert "catch(e){return JSON.stringify({id:id,open:true})}" in SAVE_DRAFT.replace("\n", "")


async def test_discard_draft_passes_the_saved_copy_id_when_given():
    mail, mac = drafts(json.dumps({"open": False}), json.dumps({"open": False}))
    assert await mail.discard_draft(4, "Plans") == (
        "Discarded the draft draft:4 «Plans»; the draft is closed."
    )
    line = await mail.discard_draft(4, "Plans", 12)
    assert mac.scripts[0] == (DISCARD_DRAFT, ("4", "Plans", ""))
    assert mac.scripts[1] == (DISCARD_DRAFT, ("4", "Plans", "12"))
    assert line == (
        "Discarded the draft draft:4 «Plans» and its saved copy id:12; the draft is closed."
    )


async def test_discard_draft_names_the_open_draft_when_only_the_copy_was_deleted():
    mail, mac = drafts(json.dumps({"open": True}))
    line = await mail.discard_draft(4, "Plans", 12)
    assert line == (
        "Deleted the saved copy id:12, but its window is still open: draft:4 «Plans» remains open."
    )


async def test_delete_draft_deletes_the_saved_copy_by_id():
    mail, mac = drafts("ok")
    line = await mail.delete_draft(12)
    assert mac.scripts[0] == (DELETE_DRAFT, ("12",))
    assert line == "Deleted the saved draft id:12."


def test_drafts_are_addressed_by_position_and_subject_not_by_id():
    assert "byId" not in FIND_DRAFT
    assert "subs[i]!==subject" in FIND_DRAFT
    assert "Two open drafts" in FIND_DRAFT
    assert "mail.save(m);" in SAVE_DRAFT.replace("\n", "")
    assert "mail.delete(m)" in SAVE_DRAFT
    assert "mail.delete(m)" in DISCARD_DRAFT


async def test_send_draft_sends_the_open_draft_by_position_and_subject():
    mail, mac = drafts()
    assert await mail.send_draft(4, "Plans") == "Sent the draft draft:4 «Plans»."
    assert mac.scripts == [(SEND_DRAFT, ("4", "Plans"))]
    assert mac.limits == [480.0]


async def test_a_draft_window_stays_in_front():
    mail, mac = drafts(json.dumps({"draft": 3, "subject": "Plans"}))
    await mail.open_reply(12, "work", "inbox", False)
    assert mac.ran(RAISE) == []


async def test_drafts_returns_the_open_and_the_saved_drafts():
    listing = {"open": [{"draft": 1, "subject": "Plans"}], "saved": [{"id": 12}]}
    mail, mac = drafts(json.dumps(listing))
    assert await mail.drafts() == listing
    assert mac.scripts[0][0] == LIST_DRAFTS
