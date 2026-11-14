from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.records.file_entry import FileEntry


class FoundFiles(BaseModel):
    """The first entries of a file search or a folder listing, and how many there are in all.

    The entries keep the order the search or the listing gave them. `status` is `complete` when
    the search or listing finished, `guarded` when it stopped at its runaway guard, so `total`
    counts only what arrived before it, and `timed_out` when the search ran past its time limit,
    so the entries hold what arrived before it.
    """

    entries: list[FileEntry]
    total: int
    status: Literal["complete", "guarded", "timed_out"]
