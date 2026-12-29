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
