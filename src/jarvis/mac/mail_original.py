from pydantic import BaseModel


class MailOriginal(BaseModel):
    """One received message as a reply or a forward quotes it.

    `date` is the local receipt time as the attribution line writes it; `account_address` is
    the first address of the account that received it, the sender of a reply or a forward.
    `reply_recipients(reply_all, own)` returns the To and Cc lists of a reply, and
    `reply_text(body)` and `forward_text(body)` return the whole text of each, the approved
    body first.
    """

    message_id: int
    account: str
    mailbox: str
    sender: str
    reply_to: str
    subject: str
    date: str
    to: list[str]
    cc: list[str]
    content: str
    attachments: list[str]
    account_address: str

    def reply_subject(self) -> str:
        """Returns the subject with one `Re: ` in front."""
        if self.subject.lower().startswith("re:"):
            return self.subject
        return f"Re: {self.subject}"

    def forward_subject(self) -> str:
        """Returns the subject with one `Fwd: ` in front."""
        if self.subject.lower().startswith(("fwd:", "fw:")):
            return self.subject
        return f"Fwd: {self.subject}"

    def reply_recipients(self, reply_all: bool, own: set[str]) -> tuple[list[str], list[str]]:
        """Returns the To and Cc lists as Mail's reply addresses them.

        To holds the reply-to address, else the sender; with `reply_all`, Cc holds the
        other recipients. `own` holds the owner's addresses, lower-cased; any recipient
        holding one of them stays off the Cc list.
        """
        to = [self.reply_to or self.sender]
        if not reply_all:
            return to, []
        cc = [
            address
            for address in [*self.to, *self.cc]
            if not any(mine in address.lower() for mine in own)
        ]
        return to, cc

    def reply_text(self, body: str) -> str:
        """Returns the body, a blank line, the attribution and the original quoted with `> `."""
        quoted = "\n".join(f"> {line}" for line in self.content.splitlines())
        return f"{body}\n\nOn {self.date}, {self.sender} wrote:\n{quoted}"

    def forward_text(self, body: str) -> str:
        """Returns the body, the forwarded-message header block and the original text."""
        return (
            f"{body}\n\n"
            "---------- Forwarded message ----------\n"
            f"From: {self.sender}\n"
            f"Date: {self.date}\n"
            f"Subject: {self.subject}\n"
            f"To: {', '.join(self.to)}\n\n"
            f"{self.content}"
        )
