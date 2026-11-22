from pydantic import BaseModel


class Confirmation(BaseModel):
    """The owner's answer to a read-back.

    `turn_id` is the latest user turn since the read-back, None when nobody has answered, and
    `refusal` names what keeps that turn from confirming, None when it confirms.
    """

    turn_id: str | None
    refusal: str | None
