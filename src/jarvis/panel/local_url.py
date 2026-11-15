"""The pure rule that decides whether a panel page may load a URL."""

import os
from urllib.parse import unquote, urlsplit

INLINE_SCHEMES = {"about", "data", "blob"}
FILE_HOSTS = {"", "localhost"}


def allowed(url: str, root: str) -> bool:
    """Returns whether a page under `root` may load `url`.

    Args:
        url: The absolute URL the page asks for.
        root: The folder the page may read.

    Returns:
        True for a file URL under `root` on this machine and for the inline schemes; False for
        every other URL, a malformed URL included.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme == "file":
        if parts.netloc.lower() not in FILE_HOSTS:
            return False
        path = os.path.normpath(unquote(parts.path))
        if not os.path.isabs(path):
            return False
        folder = os.path.normpath(root)
        return path == folder or os.path.commonpath([path, folder]) == folder
    return parts.scheme in INLINE_SCHEMES
