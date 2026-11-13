from typing import NamedTuple


class ScanHit(NamedTuple):
    """The category and source expression of the first pattern a text matches."""

    category: str
    pattern: str
