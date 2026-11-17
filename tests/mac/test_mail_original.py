from jarvis.mac.mail_original import MailOriginal


def an_original(subject: str = "Plan") -> MailOriginal:
    """Returns one message to the owner and Bo."""
    return MailOriginal(
        message_id=7,
        account="iCloud",
        mailbox="INBOX",
        sender="Maya <maya@example.com>",
        reply_to="",
        subject=subject,
        date="Sat 14 Nov 2026 at 09:30",
        to=["Denis <Denis@Example.com>", "ann@example.com"],
        cc=["Bo <bo@example.com>"],
        content="Line one\nLine two",
        attachments=[],
        account_address="denis@example.com",
    )


def test_subjects_take_one_prefix():
    assert an_original().reply_subject() == "Re: Plan"
    assert an_original("RE: Plan").reply_subject() == "RE: Plan"
    assert an_original().forward_subject() == "Fwd: Plan"
    assert an_original("Fwd: Plan").forward_subject() == "Fwd: Plan"


def test_reply_all_copies_everyone_but_the_owner():
    assert an_original().reply_recipients(False, {"denis@example.com"}) == (
        ["Maya <maya@example.com>"], []
    )
    assert an_original().reply_recipients(True, {"denis@example.com"}) == (
        ["Maya <maya@example.com>"], ["ann@example.com", "Bo <bo@example.com>"]
    )


def test_a_reply_to_address_takes_the_sender_place():
    original = an_original().model_copy(update={"reply_to": "list@example.com"})
    assert original.reply_recipients(False, set()) == (["list@example.com"], [])


def test_reply_text_quotes_the_original_under_an_attribution():
    assert an_original().reply_text("Yes.") == (
        "Yes.\n\nOn Sat 14 Nov 2026 at 09:30, Maya <maya@example.com> wrote:\n"
        "> Line one\n> Line two"
    )


def test_forward_text_carries_the_header_block_and_the_original():
    assert an_original().forward_text("FYI") == (
        "FYI\n\n---------- Forwarded message ----------\n"
        "From: Maya <maya@example.com>\nDate: Sat 14 Nov 2026 at 09:30\nSubject: Plan\n"
        "To: Denis <Denis@Example.com>, ann@example.com\n\nLine one\nLine two"
    )
