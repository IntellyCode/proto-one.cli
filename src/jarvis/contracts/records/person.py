from pydantic import BaseModel


class Person(BaseModel):
    """One person Jarvis knows, as stored in the `persons` table.

    A named person carries `name`; a guest carries `guest_number` and is labelled `Guest N`
    until its name is learned. `last_spoken_ts` is the time of the person's latest speech.
    """

    person_id: str
    name: str | None
    guest_number: int | None
    created_ts: float
    last_spoken_ts: float | None
