"""The arguments of the Books tools."""

from pydantic import Field

from jarvis.mac.tool_reply import Limit
from jarvis.tools import SHOWN, Args

ASSET = "The book's id, as books_search lists it."


class Search(Args):
    """Which books to list."""

    query: str = Field("", description="Words of the title, author or collection.")
    collection: str = Field(
        "", description="Words of a collection the book sits in, such as PDFs or Finished."
    )
    limit: Limit = 50


class Book(Args):
    """A book named."""

    asset_id: str = Field(description=ASSET)


class Read(Book):
    """What of a book to read."""

    chapter: int = Field(
        None, ge=0, description="The EPUB chapter's number, as books_contents lists it."
    )
    first_page: int = Field(1, ge=1, description="The first PDF page to read, counted from 1.")
    last_page: int = Field(
        None, ge=1, description="The last PDF page to read; left out, the first page alone."
    )
    offset: int = Field(
        0,
        ge=0,
        description="The character the text starts at, as a previous read gave it.",
        json_schema_extra=SHOWN,
    )
    max_chars: int = Field(
        None, ge=1, description="The most characters to return; the configured cap by default."
    )


class Highlights(Args):
    """Which highlights to list."""

    asset_id: str = Field(
        "", description="The book's id, as books_search lists it; left out, every book."
    )
    query: str = Field("", description="Words the highlight or its note holds.")
    limit: int = Field(
        50,
        ge=1,
        le=500,
        description="How many to list, at most 500.",
        json_schema_extra=SHOWN,
    )
