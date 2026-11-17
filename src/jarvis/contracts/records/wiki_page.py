from typing import Literal

from pydantic import BaseModel


class WikiPage(BaseModel):
    """One wiki page with its front matter, `[[links]]`, digest and body.

    `path` is relative to the wiki root and `text` is the body without front matter. A chapter
    of an Apple Books book has level `book` and the path `book:<asset id>#<chapter>`.
    """

    path: str
    section: str
    level: Literal["concept", "source", "book", "other"]
    title: str
    authors: list[str]
    year: int | None
    tags: list[str]
    links: list[str]
    sha256: str
    text: str
