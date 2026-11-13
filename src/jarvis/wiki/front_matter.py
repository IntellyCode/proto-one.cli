"""Pure functions that split wiki page front matter from the body and list `[[links]]`."""

import re
from typing import Any

import yaml

_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n?", re.DOTALL)
_LINK = re.compile(r"\[\[([^\]|#]+)[^\]]*\]\]")


def parse(text: str) -> tuple[dict[str, Any], str]:
    """Splits a page into its YAML front matter and its body.

    Args:
        text: The whole page.

    Returns:
        The front matter mapping, empty for a page without one and empty for a block holding
        no mapping, and the body after it.
    """
    match = _FRONT_MATTER.match(text)
    if match is None:
        return {}, text
    loaded = yaml.safe_load(match.group(1))
    return (loaded if isinstance(loaded, dict) else {}), text[match.end() :]


def links(text: str) -> list[str]:
    """Returns the distinct `[[target]]` link targets of `text` in order of first appearance.

    The target is the part before any `|` label or `#` anchor.
    """
    return list(dict.fromkeys(target.strip() for target in _LINK.findall(text)))
