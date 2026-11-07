"""Prefixed ULID identifiers."""

from ulid import ULID


def new_id(prefix: str) -> str:
    """Returns a new identifier of the form `<prefix>-<ULID>`, for example `T-01J...`."""
    return f"{prefix}-{ULID()}"
