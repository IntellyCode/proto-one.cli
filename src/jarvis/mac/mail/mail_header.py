from datetime import datetime
from typing import Self

from pydantic import BaseModel


class MailHeader(BaseModel):
    """One Mail message as its mailbox lists it: sender, subject, receipt time and state.

    `account` and `mailbox` name the address that reaches the message, the unified inbox by
    default. `read` and `flagged` carry the message's read and flagged state. `received_by`
    names the account that received the message, and `to` and `cc` its recipients, when a
    header read fills them.
    """

    message_id: int
    sender: str
    subject: str
    received_ts: float
    account: str = ""
    mailbox: str = "inbox"
    read: bool = False
    flagged: bool = False
    received_by: str = ""
    to: list[str] = []
    cc: list[str] = []

    @classmethod
    def parse(cls, item: dict, account: str, mailbox: str) -> Self:
        """Returns the header a script wrote.

        Args:
            item: The script's record of one message.
            account: The account asked, for a record that names none.
            mailbox: The mailbox asked, likewise.
        """
        return cls(
            message_id=int(item["id"]),
            sender=item["from"],
            subject=item["subject"],
            received_ts=datetime.fromisoformat(item["date"].replace("Z", "+00:00")).timestamp(),
            account=item.get("account", account),
            mailbox=item.get("mailbox", mailbox),
            read=bool(item.get("read", False)),
            flagged=bool(item.get("flagged", False)),
            received_by=item.get("received_by", ""),
            to=list(item.get("to", [])),
            cc=list(item.get("cc", [])),
        )
