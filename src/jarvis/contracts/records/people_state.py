from pydantic import BaseModel

from jarvis.contracts.records.person import Person
from jarvis.contracts.records.track_state import TrackState


class PeopleState(BaseModel):
    """The people state of one conversation.

    `tracks` are the voice tracks in track order with `current` the latest segment's track,
    `guests` maps a track index to its temporary guest, and `present` lists the people present in
    order of first speech.
    """

    tracks: list[TrackState]
    current: int | None
    guests: dict[int, Person]
    present: list[Person]
