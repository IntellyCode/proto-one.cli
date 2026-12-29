import os
from collections.abc import Callable

from jarvis.mac.checked_path import checked_path


def mail_path(path: str, check: Callable[[str], str | None], rule: str) -> str:
    """Returns the real path of a file or folder a Mail tool was given.

    Args:
        path: The absolute path as given.
        check: As `checked_path`.
        rule: As `checked_path`.

    Raises:
        ValueError: The path is relative, or the check refuses it.
    """
    if not path.startswith("/"):
        raise ValueError(f"Give {path} as an absolute path starting with /.")
    return checked_path(os.path.realpath(path), check, rule)
