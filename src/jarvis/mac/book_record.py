from pydantic import BaseModel


class BookRecord(BaseModel):
    """One book of the owner's Apple Books library.

    `asset_id` is the id Books and its annotations share; `kind` is `epub`, `pdf`, `audiobook`
    or `other`; `path` is the book's file on this Mac, empty when Books keeps none; `collections`
    names the collections that hold it; `progress` is the share read, 0 to 1; `store_bought`
    marks a book from Apple's store, whose text FairPlay keeps closed.
    """

    asset_id: str
    title: str
    author: str
    kind: str
    path: str
    collections: list[str]
    progress: float
    finished: bool
    store_bought: bool
