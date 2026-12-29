"""The Mail mailbox and account tools."""

import os
from collections.abc import Callable

from jarvis.mac.checked_path import given_path
from jarvis.mac.mail.mail_log import logged
from jarvis.mac.mail.mail_mailboxes import MailMailboxes
from jarvis.mac.mail.mailbox_args import Check, Mailbox, MailboxOp
from jarvis.mac.mail.names import names
from jarvis.tools import Act, Tool
from jarvis.tools.reply import EMPTY_SCHEMA

NEEDED = {
    "add": ("account", "name"),
    "rename": ("account", "name", "new_name"),
    "move": ("account", "name", "to_mailbox"),
    "import": ("path",),
}


class MailboxTools:
    """The Mail mailbox and account tools.

    `mail_mailbox_add` imports a mailbox only from a path `readable` opens.
    """

    def __init__(self, mailboxes: MailMailboxes, readable: Callable[[str], str | None]):
        self._mailboxes = mailboxes
        self._readable = readable

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the mailbox tools."""
        return [
            Tool(
                "mail_accounts",
                "Lists every Mail account with its addresses and each mailbox with its unread "
                "count.\n"
                "\n"
                "- One account per line; a last line holds the signature names.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._accounts,
                agents=True,
                reads=True,
            ),
            Tool(
                "mail_mailboxes",
                "Lists Mail's mailboxes with their unread counts: the All mailboxes, On My Mac, "
                "and every account's mailboxes.\n"
                "\n"
                "- One mailbox per line: `account/name`, or the All name alone, then the unread "
                "count.\n"
                "- `mail_list` reads a mailbox: All Inboxes, All Sent, All Junk, All Bins and All "
                "Drafts are `inbox`, `sent`, `junk`, `trash` and `drafts` with no account.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._list,
                agents=True,
                reads=True,
            ),
            Tool(
                "mail_check",
                "Asks Mail to check for new mail now and returns a line saying what Mail is "
                "doing.\n"
                "\n"
                "- `account` checks one account.\n"
                "- `sync` with `account` synchronizes that account's mailboxes with its server.",
                Check,
                Act.LOOK,
                self._check,
                agents=True,
            ),
            Tool(
                "mail_mailbox_add",
                "Adds, renames, moves and imports Mail mailboxes and returns a line naming the "
                "result.\n"
                "\n"
                "- `op` is add (the default), rename, move or import.\n"
                "- add takes `account`, as `mail_accounts` wrote it, and `name`; rename takes "
                "`account`, "
                "`name` and `new_name`; move takes `account` and `name` with `to_account` and "
                "`to_mailbox`; import takes `path`.\n"
                "- `path` is an absolute path to a Mail mailbox folder or an mbox file inside a "
                "folder "
                "the task may read; Mail files the import under On My Mac.",
                MailboxOp,
                Act.CHANGE,
                self._change,
            ),
            Tool(
                "mail_mailbox_delete",
                "Deletes a mailbox with every message in it and returns a line naming it.",
                Mailbox,
                Act.JUDGED,
                self._delete,
            ),
        ]

    async def _accounts(self, args: dict) -> str:
        accounts = await self._mailboxes.accounts()
        if not accounts:
            return "No Mail account."
        signatures = await self._mailboxes.signatures()
        return "\n".join([*map(_account_line, accounts), f"Signatures: {names(signatures)}"])

    async def _list(self, args: dict) -> str:
        return "\n".join(map(_mailbox_line, await self._mailboxes.mailboxes()))

    async def _check(self, args: Check) -> str:
        if args.sync and not args.account:
            return "sync takes the account to synchronize."
        return await self._mailboxes.check(args.account, args.sync)

    async def _change(self, args: MailboxOp) -> str:
        missing = [key for key in NEEDED[args.op] if key not in args.model_fields_set]
        if missing:
            return f"{args.op} takes {', '.join(missing)}."
        if args.op == "import":
            real = given_path(
                args.path, self._readable, "Mailbox imports come from the readable folders"
            )
            if not os.path.exists(real):
                raise ValueError(f"{args.path} names nothing to import.")
            return await self._mailboxes.import_mailbox(real)
        if args.op == "rename":
            return await self._mailboxes.rename_mailbox(args.account, args.name, args.new_name)
        if args.op == "move":
            return await self._mailboxes.move_mailbox(
                args.account, args.name, args.to_account, args.to_mailbox
            )
        return await self._mailboxes.add_mailbox(args.account, args.name)

    async def _delete(self, args: Mailbox) -> str:
        return await logged(
            "mailbox delete",
            "",
            lambda: self._mailboxes.delete_mailbox(args.account, args.name),
        )


def _mailbox_line(box: dict) -> str:
    name = f"{box['account']}/{box['name']}" if box["account"] else box["name"]
    return f"{name}: {box['unread']:,} unread"


def _account_line(account: dict) -> str:
    addresses = ", ".join(account["emailAddresses"])
    boxes = ", ".join(
        f"{box['name']} ({box['unreadCount']} unread)" for box in account["mailboxes"]
    )
    return f"{account['name']}: {addresses}; mailboxes {boxes}"
