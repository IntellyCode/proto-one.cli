"""The arguments of the WhatsApp tools."""

from typing import Literal

from pydantic import Field

from jarvis.tools import SHOWN, Args
from jarvis.tools.send_approval import CONFIRM


class Chats(Args):
    """Which chat names to list."""

    query: str = Field("", description="Part of a chat name; leave out for the visible chat list.")


class Chat(Args):
    """A chat named."""

    chat: str = Field(description="The chat's exact name.")


class Scroll(Args):
    """What to scroll, and how far."""

    area: Literal["chats", "messages"] = Field(
        description="The chat list or the messages of the open chat."
    )
    direction: Literal["up", "down"]
    pages: int = Field(1, ge=1, le=10, json_schema_extra=SHOWN)


class Send(Chat):
    """A message for a chat."""

    message: str = Field(description="The message text; lines allowed.")
    confirm: str = Field("", description=CONFIRM["description"])


class SendFile(Chat):
    """A file for a chat."""

    path: str = Field(description="The absolute path of the file.")
    kind: Literal["file", "photo"] = Field(
        "file",
        description="photo sends through Photos and videos, file through File.",
        json_schema_extra=SHOWN,
    )
    caption: str = Field("", description="A caption under the file.")
    confirm: str = Field("", description=CONFIRM["description"])


class Call(Chat):
    """A call with a chat."""

    kind: Literal["voice", "video"]
