from pydantic import BaseModel


class Place(BaseModel):
    """A remembered folder or file: what it holds, when and how often it was used.

    `stale_ts` is the time the place was found gone, or None while it exists.
    """

    path: str
    what: str
    last_used_ts: float
    uses: int
    created_ts: float
    stale_ts: float | None = None
