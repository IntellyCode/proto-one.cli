"""The arguments of the Mail draft tools."""

from pydantic import Field

from jarvis.mac.mail.message_args import Box
from jarvis.tools import Args
from jarvis.tools.send_approval import CONFIRM

SAVED_COPY = "The saved copy's id, the number after `id:`."


class Send(Args):
    """The open draft to send."""

    subject: str = Field("", description="The open draft's subject, as `mail_drafts` wrote it.")
    draft: int = Field(None, description="The number after `draft:` that `mail_drafts` wrote.")
    previous: int = Field(
        None, description="The saved copy id the preview named, passed with `confirm`."
    )
    confirm: str = Field("", description=CONFIRM["description"])


class NewDraft(Box):
    """A new message, a reply or a forward to open."""

    to: list[str] = Field(
        [], description="The recipients' addresses, for example ['anna@example.com']."
    )
    cc: list[str] = Field(
        [], description="The copied recipients' addresses, for example ['bo@example.com']."
    )
    bcc: list[str] = Field([], description="The blind-copied recipients' addresses.")
    subject: str = Field("", description="The subject line.")
    sender: str = Field(
        "",
        alias="from",
        description="An account address to write from, the default account when left out.",
    )
    attachments: list[str] = Field(
        [], description="The attachments' absolute paths, for example ['/Users/alex/slides.pdf']."
    )
    signature: str = Field("", description="A signature's name as Mail holds it.")
    reply_to: int = Field(
        None, description="The id of the message to reply to, the number after `id:`."
    )
    reply_all: bool = Field(
        False, description="True answers every recipient; false answers the sender only."
    )
    forward_of: int = Field(
        None, description="The id of the message to forward, the number after `id:`."
    )


class OpenDraft(Args):
    """An open draft named."""

    draft: int = Field(description="The number after `draft:` that `mail_drafts` wrote.")
    subject: str = Field(description="The draft's subject, as `mail_drafts` wrote it.")


class Text(OpenDraft):
    """Text for an open draft."""

    body: str = Field(description="The text to paste.")


class Discard(OpenDraft):
    """A draft to close unsaved, and its saved copy."""

    message_id: int = Field(None, description=SAVED_COPY)


class SavedDraft(Args):
    """A saved draft named."""

    message_id: int = Field(
        description="The message's id, the number after `id:` that a mail list wrote."
    )
