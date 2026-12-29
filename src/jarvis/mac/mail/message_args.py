"""The arguments of the Mail message tools."""

from typing import Literal

from pydantic import Field

from jarvis.mac.tool_reply import Count
from jarvis.tools import SHOWN, Args
from jarvis.tools.send_approval import CONFIRM

SEARCH_DAYS = 90
"""How many days back `mail_search` reaches unless a call names more."""

BACKGROUND_COLORS = ("blue", "gray", "green", "orange", "purple", "red", "yellow", "none")
FLAG_COLORS = {
    "red": 0,
    "orange": 1,
    "yellow": 2,
    "green": 3,
    "blue": 4,
    "purple": 5,
    "gray": 6,
}


class Box(Args):
    """A mailbox named."""

    account: str = Field("", description="The account's name; the unified inbox when left out.")
    mailbox: str = Field(
        "inbox", description="The mailbox's name, for example 'Archive'; the inbox when left out."
    )


class Message(Box):
    """One message named."""

    message_id: int = Field(
        description="The message's id, the number after `id:` that a mail list wrote."
    )


class Listing(Box):
    """One page of a mailbox."""

    n: Count = 20
    offset: int = Field(
        0,
        ge=0,
        description="How many of the newest messages to skip; 0 by default.",
        json_schema_extra=SHOWN,
    )
    unread_only: bool = Field(False, description="True lists unread messages only.")
    flagged_only: bool = Field(False, description="True lists flagged messages only.")


class Unread(Box):
    """The newest unread messages of a mailbox."""

    n: Count = 20


class Search(Box):
    """What to look for, and where."""

    query: str = Field(description="The word or phrase the subject or the sender holds.")
    n: int = Field(
        10,
        ge=1,
        le=200,
        description="How many to list, newest first, at most 200; 10 by default.",
        json_schema_extra=SHOWN,
    )
    days: int = Field(
        None, ge=1, description=f"How many days back to search; {SEARCH_DAYS} by default."
    )
    unread_only: bool = Field(False, description="True lists only the messages still unread.")


class Read(Message):
    """A message and what of it to return."""

    headers: bool = Field(False, description="True adds every header line.")
    source: bool = Field(False, description="True adds the raw message source.")
    show: bool = Field(False, description="True opens the message in a Mail window for the owner.")
    save_attachments_to: str = Field(
        "",
        description="An absolute folder inside the write folders, for "
        "example '/Users/alex/Downloads'.",
    )


class Mark(Message):
    """The states to set on a message."""

    mark_read: bool = Field(
        None, alias="read", description="True marks the message read; false marks it unread."
    )
    flagged: bool = Field(None, description="True sets the flag; false takes it away.")
    flag_color: Literal["red", "orange", "yellow", "green", "blue", "purple", "gray"] = Field(
        None, description="The flag's colour."
    )
    junk: bool = Field(None, description="True marks the message junk; false clears it.")
    color: Literal[BACKGROUND_COLORS] = Field(
        None, description="The background colour; none clears it."
    )


class Filing(Message):
    """A message and the mailbox it goes into."""

    to_account: str = Field(
        "",
        description="The account the mailbox lives in; the unified inbox for a special mailbox "
        "such as 'archive' or 'junk'.",
    )
    to_mailbox: str = Field(description="The mailbox it goes to, for example 'Archive'.")


class Redirect(Message):
    """A message and whom it goes on to."""

    to: list[str] = Field(
        description="The recipients' addresses, for example ['anna@example.com']."
    )
    confirm: str = Field("", description=CONFIRM["description"])
