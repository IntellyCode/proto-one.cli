def clip(text: str, limit: int, note: str = "[{} more characters]") -> str:
    """Returns `text` up to `limit` characters, followed by `note` when more were there.

    Args:
        text: The long text.
        limit: The most characters kept.
        note: The line that tells the reader of the cut; `{}` takes the count left out.
    """
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n{note.format(len(text) - limit)}"


def page(text: str, offset: int, limit: int, note: str) -> str:
    """Returns the `limit` characters of `text` from `offset`, followed by `note` when more wait.

    Args:
        text: The long text.
        offset: The character the page starts at.
        limit: The most characters of the page.
        note: What tells the reader where to continue; it takes `{end}`, the next offset,
            `{rest}`, the count left, and `{total}`, the length of the text.
    """
    end = offset + limit
    if end >= len(text):
        return text[offset:]
    return text[offset:end] + note.format(end=end, rest=len(text) - end, total=len(text))
