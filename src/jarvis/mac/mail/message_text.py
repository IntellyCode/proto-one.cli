import mimetypes
from datetime import datetime

from jarvis.mac.long_text import clip


def message_text(item: dict, guard: int) -> str:
    """Returns one message as the model reads it: body, attachments, recipients and facts.

    Args:
        item: The script's record of the message.
        guard: The most characters of the body, the headers and the source, each.
    """
    lines = [_cut(item["content"], guard, "message")]
    if item["attachments"]:
        lines.append(f"[Attachments: {', '.join(map(_attachment, item['attachments']))}]")
    recipients = [
        f"{label}: {', '.join(item[key])}"
        for label, key in (("To", "to"), ("Cc", "cc"), ("Bcc", "bcc"))
        if item[key]
    ]
    if item["reply_to"]:
        recipients.append(f"Reply-To: {item['reply_to']}")
    if recipients:
        lines.append(f"[{'; '.join(recipients)}]")
    sent = datetime.fromisoformat(item["sent"].replace("Z", "+00:00")).astimezone()
    states = [
        label
        for key, label in (
            ("replied", "replied to"),
            ("forwarded", "forwarded"),
            ("redirected", "redirected"),
        )
        if item[key]
    ]
    facts = [f"Sent {sent:%a %d %b %Y %H:%M}", _size(item["size"])]
    facts.append(f"Message-ID <{item['message_id']}>")
    if states:
        facts.append(f"was {', '.join(states)}")
    lines.append(f"[{'; '.join(facts)}]")
    if "headers" in item:
        lines.append(f"[Headers]\n{_cut(item['headers'], guard, 'headers')}")
    if "source" in item:
        lines.append(f"[Source]\n{_cut(item['source'], guard, 'source')}")
    return "\n".join(lines)


def _cut(text: str, guard: int, what: str) -> str:
    return clip(text, guard, f"[The {what} continues for {{}} more characters.]")


def _size(size: int) -> str:
    return f"{size} bytes" if size < 1024 else f"{size / 1024:.0f} KB"


def _attachment(item: dict) -> str:
    kind = mimetypes.guess_type(item["name"])[0] or "unknown type"
    loaded = "" if item["downloaded"] else ", not downloaded"
    return f"{item['name']} ({kind}, {_size(item['size'])}{loaded})"
