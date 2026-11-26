from pydantic import BaseModel, ConfigDict

from jarvis.mac.text_field import TextField


class TextInsert(BaseModel):
    """Text that went into a field: the field, the text and where it starts.

    `start` is the caret's offset in UTF-16 units where the text went in, None where the field
    reports no selection.
    """

    model_config = ConfigDict(frozen=True)

    field: TextField
    start: int | None
    text: str
