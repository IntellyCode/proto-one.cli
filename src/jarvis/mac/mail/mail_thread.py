"""Which messages belong to one thread, by their Message-ID headers."""

import re
from typing import NamedTuple

from jarvis.mac.mail.mail_header import MailHeader

PREFIX = re.compile(r"^\s*((re|fwd?|aw|wg|sv)\s*(\[\d+\])?\s*:\s*)+", re.IGNORECASE)


class ThreadMail(NamedTuple):
    """One message with the header values that link it into a thread."""

    header: MailHeader
    message_id: str
    links: frozenset[str]


def stem(subject: str) -> str:
    """Returns the subject without its Re: and Fwd: prefixes, lower-cased."""
    return PREFIX.sub("", subject).strip().lower()


def thread_mail(item: dict, account: str, mailbox: str) -> ThreadMail:
    """Returns a script's record of one message and its headers, ready to link."""
    headers = item["headers"]
    ids = _tokens(headers, "Message-ID")
    return ThreadMail(
        header=MailHeader.parse(item, account, mailbox),
        message_id=ids[0] if ids else "",
        links=frozenset(_tokens(headers, "In-Reply-To") + _tokens(headers, "References")),
    )


def linked(root: ThreadMail, others: list[ThreadMail]) -> list[MailHeader]:
    """Returns `root` and every message of `others` linked to it, oldest first."""
    members = [root]
    known = {root.message_id, *root.links} - {""}
    pending = {mail.message_id: mail for mail in others if mail.message_id}
    pending.pop(root.message_id, None)
    grew = True
    while grew:
        grew = False
        for key, mail in list(pending.items()):
            if key in known or mail.links & known:
                members.append(mail)
                known |= {key, *mail.links}
                del pending[key]
                grew = True
    ordered = sorted(members, key=lambda mail: mail.header.received_ts)
    return [mail.header for mail in ordered]


def _field(headers: str, name: str) -> str:
    match = re.search(rf"^{name}:(.*(?:\r?\n[ \t].*)*)", headers, re.MULTILINE | re.IGNORECASE)
    return match.group(1) if match else ""


def _tokens(headers: str, name: str) -> list[str]:
    return re.findall(r"<([^>]+)>", _field(headers, name))
