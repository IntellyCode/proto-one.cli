from jarvis.mac.mail.mail_header import MailHeader


def test_a_mail_header_holds_the_message_fields():
    header = MailHeader(
        message_id=42,
        sender="Maya <maya@example.com>",
        subject="Tomorrow",
        received_ts=1_800_000_000.0,
        account="work",
        mailbox="Archive",
        read=True,
        flagged=True,
    )
    assert header.message_id == 42
    assert header.sender == "Maya <maya@example.com>"
    assert header.subject == "Tomorrow"
    assert header.received_ts == 1_800_000_000.0
    assert header.account == "work"
    assert header.mailbox == "Archive"
    assert header.read is True
    assert header.flagged is True


def test_a_mail_header_defaults_to_the_unified_inbox_and_unread():
    header = MailHeader(
        message_id=42,
        sender="Maya <maya@example.com>",
        subject="Tomorrow",
        received_ts=1_800_000_000.0,
    )
    assert header.account == ""
    assert header.mailbox == "inbox"
    assert header.read is False
    assert header.flagged is False
