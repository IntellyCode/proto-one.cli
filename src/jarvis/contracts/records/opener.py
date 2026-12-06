from pydantic import BaseModel


class Opener(BaseModel):
    """The content-free first line of a reply.

    `text` is the line, `label` the class it belongs to and `probability` the class's
    probability.
    """

    text: str
    label: str
    probability: float
