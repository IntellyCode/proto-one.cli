from pydantic import BaseModel


class Fallbacks(BaseModel):
    """The phrase of each speaking family, drawn when the class head is not sure of its class."""

    done: str
    wait: str
    now: str
