"""The paths the tools take from a call: made real, then asked of the access check."""

import os
import unicodedata
from collections.abc import Callable


def checked_path(path: str, check: Callable[[str], str | None], rule: str = "") -> str:
    """Returns `path` once the access check opens it.

    Args:
        path: The real, absolute path.
        check: `Access.read_reason` or `Access.write_reason`: None for an open path, else why
            it is closed.
        rule: What the refusal says first, ahead of the reason.

    Raises:
        ValueError: The check refuses the path.
    """
    reason = check(path)
    if reason is not None:
        raise ValueError(f"{rule}: {reason}." if rule else reason)
    return path


def given_path(path: str, check: Callable[[str], str | None], rule: str) -> str:
    """Returns the real path of a file or folder a call gave from the root, once it is open.

    Args:
        path: The absolute path as given, starting with /.
        check: As `checked_path`.
        rule: As `checked_path`.

    Raises:
        ValueError: The path is relative, or the check refuses it.
    """
    if not path.startswith("/"):
        raise ValueError(f"Give {path} as an absolute path starting with /.")
    return checked_path(os.path.realpath(path), check, rule)


def real_path(raw: str, taker: str) -> str:
    """Returns the real path, in NFC, of `raw`, an absolute path or one under `~`.

    Args:
        raw: The path as given.
        taker: Who takes absolute paths, as the refusal says it, such as "Safari takes".

    Raises:
        ValueError: The path is relative.
    """
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        raise ValueError(f"{raw} is relative; {taker} absolute paths.")
    return unicodedata.normalize("NFC", os.path.realpath(path))
