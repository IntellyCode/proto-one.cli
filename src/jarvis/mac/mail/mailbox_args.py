"""The arguments of the Mail mailbox and account tools."""

from typing import Literal

from pydantic import Field

from jarvis.tools import Args

ACCOUNT_NAME = "The account's name, as mail_accounts wrote it."
MAILBOX_NAME = "The mailbox's name."


class Check(Args):
    """Which account to check."""

    account: str = Field("", description="The account's name; every account when left out.")
    sync: bool = Field(False, description="True synchronizes the named account with its server.")


class MailboxOp(Args):
    """One change to the mailboxes."""

    op: Literal["add", "rename", "move", "import"] = "add"
    account: str = Field("", description=ACCOUNT_NAME)
    name: str = Field("", description=MAILBOX_NAME)
    new_name: str = Field("", description="The mailbox's new name.")
    to_account: str = Field("", description="The account of the mailbox it moves into.")
    to_mailbox: str = Field("", description="The mailbox it moves into.")
    path: str = Field("", description="The absolute path of the mailbox to import.")


class Mailbox(Args):
    """A mailbox of an account named."""

    account: str = Field(description=ACCOUNT_NAME)
    name: str = Field(description=MAILBOX_NAME)
