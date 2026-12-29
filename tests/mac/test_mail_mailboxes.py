import json

from jarvis.mac.focus_keeper import RAISE
from jarvis.mac.mail.mail_mailboxes import (
    ACCOUNTS,
    ADDRESSES,
    DELETE_MAILBOX,
    MailMailboxes,
)
from tests.mac.script_fake import ScriptedMac, mail_app


def mailboxes(*outputs: str) -> tuple[MailMailboxes, ScriptedMac]:
    """Returns `MailMailboxes` over a scripted Mac that answers its scripts with `outputs`."""
    app, mac = mail_app(*outputs)
    return MailMailboxes(app), mac


async def test_accounts_parses_the_listing():
    listed = [
        {
            "name": "work",
            "emailAddresses": ["me@work.example"],
            "mailboxes": [{"name": "Inbox", "unreadCount": 2}],
        }
    ]
    mail, mac = mailboxes(json.dumps(listed))
    assert await mail.accounts() == listed
    assert mac.scripts == [(ACCOUNTS, ())]


async def test_addresses_are_read_once_and_lowercased():
    mail, mac = mailboxes('[["Alex@Example.com"], ["d@example.org"]]')
    expected = {"alex@example.com", "d@example.org"}
    assert await mail.addresses() == expected
    assert await mail.addresses() == expected
    assert mac.scripts == [(ADDRESSES, ())]


async def test_delete_mailbox_takes_the_long_limit_and_gives_the_front_back():
    mail, mac = mailboxes()
    line = await mail.delete_mailbox("work", "Receipts")
    assert line == "Deleted the mailbox Receipts from work."
    assert mac.scripts == [(DELETE_MAILBOX, ("work", "Receipts"))]
    assert mac.limits == [480.0]
    assert mac.ran(RAISE) == [("501",)]
