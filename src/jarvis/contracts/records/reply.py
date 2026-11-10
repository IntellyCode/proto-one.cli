from pydantic import BaseModel

from jarvis.contracts.literals import HumourType


class Reply(BaseModel):
    """A voice or mind reply as `ReplyReader` reads it.

    `text` is the reply as spoken and `humour` the humour types its tags named, in order.
    `nothing` marks the `<|nothing|>` reply, whose text is empty.
    """

    text: str
    humour: list[HumourType]
    nothing: bool
