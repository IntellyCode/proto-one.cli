from typing import Literal

from pydantic import BaseModel


class FileEntry(BaseModel):
    """One file or folder: its absolute path, its kind, its size and its modification time.

    `size` holds the file's size in bytes, and None for a folder. `opened` is the time the owner
    last opened it, when Spotlight records one.
    """

    path: str
    kind: Literal["file", "folder"]
    size: int | None
    modified: float
    opened: float | None = None
