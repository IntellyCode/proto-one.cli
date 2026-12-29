import difflib

CONTEXT = 6


def word_changes(before: str, after: str) -> str:
    """Returns the words that differ from `before` to `after`, each change in its place.

    A change is one line: up to six words before it, the removed words as `[- ... -]`, the added
    words as `[+ ... +]`, and up to six words after it. Returns an empty string when both texts
    hold the same words.

    Args:
        before: The text the change starts from.
        after: The text with the change applied.
    """
    old = before.split()
    new = after.split()
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    lines = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        parts = [" ".join(old[max(0, i1 - CONTEXT) : i1])]
        if i2 > i1:
            parts.append(f"[- {' '.join(old[i1:i2])} -]")
        if j2 > j1:
            parts.append(f"[+ {' '.join(new[j1:j2])} +]")
        parts.append(" ".join(old[i2 : i2 + CONTEXT]))
        lines.append(" ".join(part for part in parts if part))
    return "\n".join(lines)


def closest(text: str, candidates: list[str]) -> str:
    """Returns the candidate that shares the most words with `text`, the first of equals.

    A candidate that holds the same words as `text` is passed over. Returns an empty string
    when no other candidate is left.
    """
    words = text.split()
    others = [candidate for candidate in candidates if candidate.split() != words]
    return max(
        others,
        key=lambda other: difflib.SequenceMatcher(
            None, other.split(), words, autojunk=False
        ).ratio(),
        default="",
    )
