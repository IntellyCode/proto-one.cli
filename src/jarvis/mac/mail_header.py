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
