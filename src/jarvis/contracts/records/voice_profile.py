from pydantic import BaseModel


class VoiceProfile(BaseModel):
    """The stored voice of one person: its gallery of embeddings and their centroid.

    `n_updates` counts the matches that updated the profile.
    """

    person_id: str
    centroid: list[float]
    embeddings: list[list[float]]
    n_updates: int
    updated_ts: float
