from pydantic import BaseModel


class Aside(BaseModel):
    """One spoken aside over the mind's thinking; empty text marks a window left silent."""

    text: str
