from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ContentBlock(BaseModel):
    """One block of a transcript message; text blocks carry `text`."""

    model_config = ConfigDict(extra="ignore")

    type: str
    text: str | None = None


class TranscriptMessage(BaseModel):
    """The `message` of a transcript entry: a string or a list of blocks."""

    model_config = ConfigDict(extra="ignore")

    content: str | list[ContentBlock]

    def text(self) -> str:
        """The string content, or the text blocks joined by blank lines."""
        if isinstance(self.content, str):
            return self.content
        return "\n\n".join(b.text for b in self.content if b.type == "text" and b.text)


class TranscriptLine(BaseModel):
    """The fields the bridge reads from one `user`, `assistant` or `system` transcript entry."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    type: str
    subtype: str | None = None
    uuid: str | None = None
    is_sidechain: bool = Field(default=False, alias="isSidechain")
    origin: dict[str, Any] | None = None
    message: TranscriptMessage | None = None
    attachment: dict[str, Any] | None = None

    @property
    def peer(self) -> str | None:
        """The sender of a peer message, and None for any other entry.

        A peer message sits in the entry's `origin`; one delivered inside a running turn sits in
        the `origin` of the entry's `attachment`.
        """
        origin = self.origin or (self.attachment or {}).get("origin")
        if isinstance(origin, dict) and origin.get("kind") == "peer":
            return str(origin.get("from"))
        return None

    @property
    def starts_turn(self) -> bool:
        """True for a `user` entry that holds typed text or a peer message."""
        if self.type != "user" or self.message is None:
            return False
        return self.peer is not None or isinstance(self.message.content, str)
