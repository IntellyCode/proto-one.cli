import json
import os
from pathlib import Path

from jarvis.mac.mail.mail_mailboxes import (
    IMPORT_MAILBOX,
    MOVE_MAILBOX,
    RENAME_MAILBOX,
    MailMailboxes,
)
from jarvis.mac.mail.mailbox_tools import MailboxTools
from jarvis.tools import Tool
from tests.mac.mail_tools_fake import call
from tests.mac.script_fake import ScriptedMac, mail_app


def mailbox_tools(*outputs: str) -> tuple[list[Tool], ScriptedMac]:
    """Returns the mailbox tools over a scripted Mac that answers with `outputs`."""
    app, mac = mail_app(*outputs)
    return MailboxTools(MailMailboxes(app), lambda path: None).tools(), mac


async def test_accounts_lists_each_account_its_mailboxes_and_the_signatures():
    accounts = [
        {
            "name": "work",
            "emailAddresses": ["maya@example.org"],
            "mailboxes": [
                {"name": "Inbox", "unreadCount": 3},
                {"name": "Archive", "unreadCount": 0},
            ],
        }
    ]
    tools, _ = mailbox_tools(json.dumps(accounts), '["Work", "Home"]')
    assert await call(tools, "mail_accounts", {}) == (
        "work: maya@example.org; mailboxes Inbox (3 unread), Archive (0 unread)\n"
        "Signatures: Work, Home"
    )


async def test_mailboxes_lists_each_mailbox_with_its_unread_count():
    boxes = [
        {"account": "", "name": "All Inboxes", "unread": 1003},
        {"account": "iCloud", "name": "INBOX", "unread": 2},
    ]
    tools, _ = mailbox_tools(json.dumps(boxes))
    assert await call(tools, "mail_mailboxes", {}) == (
        "All Inboxes: 1,003 unread\niCloud/INBOX: 2 unread"
    )


async def test_check_synchronizes_a_named_account_only():
    tools, mac = mailbox_tools()
    refused = await call(tools, "mail_check", {"sync": True})
    assert refused == "sync takes the account to synchronize."
    await call(tools, "mail_check", {"account": "iCloud", "sync": True})
    assert [args for _, args in mac.scripts] == [("iCloud", "true")]


async def test_the_mailbox_ops_rename_move_and_import(tmp_path):
    archive = Path(os.path.realpath(tmp_path)) / "old.mbox"
    archive.mkdir()
    tools, mac = mailbox_tools()
    for args in (
        {"op": "rename", "account": "work", "name": "Old", "new_name": "New"},
        {"op": "move", "account": "work", "name": "New", "to_account": "work", "to_mailbox": "A"},
        {"op": "import", "path": str(archive)},
    ):
        await call(tools, "mail_mailbox_add", args)
    assert await call(tools, "mail_mailbox_add", {"op": "rename", "account": "work"}) == (
        "rename takes name, new_name."
    )
    assert mac.scripts == [
        (RENAME_MAILBOX, ("work", "Old", "New")),
        (MOVE_MAILBOX, ("work", "New", "", "work", "A")),
        (IMPORT_MAILBOX, (str(archive),)),
    ]
