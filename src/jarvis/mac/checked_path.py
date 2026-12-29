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
