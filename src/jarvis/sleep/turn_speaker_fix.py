from pydantic import BaseModel


class TurnSpeakerFix(BaseModel):
    """A user turn the memory pass moves to another person.

    `from_person_id` is the person the turn carried, the owner's id for a turn stored without
    one, and `to_person_id` the person a correction in the conversation names.
    """

    turn_id: str
    from_person_id: str
    to_person_id: str
