from pydantic import BaseModel


class BookPick(BaseModel):
    """One chapter of an Apple Books book offered for reading.

    `id` is `book:<asset id>#<chapter>`; `place` names the chapter or the pages it covers;
    `progress` is the share of the book read, 0 to 1.
    """

    id: str
    title: str
    author: str
    place: str
    progress: float
