def joined_text(parts: list[str]) -> str:
    """Returns `parts` in one text, adding a space where neither side of a join has whitespace."""
    text = ""
    for part in parts:
        if text and not text[-1].isspace() and not part[0].isspace():
            text += " "
        text += part
    return text.strip()
