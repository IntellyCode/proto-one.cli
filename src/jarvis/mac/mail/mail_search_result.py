from pydantic import BaseModel

from jarvis.mac.mail.mail_header import MailHeader


class MailSearchResult(BaseModel):
    """What one Mail search found: the newest matching headers and the inboxes it skipped.

    `skipped` names each account whose inbox missed its time limit during the search.
    """

    headers: list[MailHeader]
    skipped: list[str] = []
