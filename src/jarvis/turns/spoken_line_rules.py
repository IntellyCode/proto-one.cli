"""The pattern of internal names in lines Jarvis speaks."""

import re

PATTERN = re.compile(
    r"\b(sleep agent|consolidator|worker|memory store|database|responder|context block"
    r"|jarvis-context|will come to you|reach(?:es)? you by itself|will be delivered)\b"
    r"|\bK-[0-9A-Z]{10,}\b",
    re.IGNORECASE,
)


class SelfReferenceCheck:
    """Finds the words of a reply that name Jarvis's internals or hand its work off.

    It matches component names, task ids and passive phrasings of research coming back by
    itself.
    """

    def matches(self, text: str) -> list[str]:
        """Returns every match of `PATTERN` in `text`, in text order."""
        return [match.group(0) for match in PATTERN.finditer(text)]
