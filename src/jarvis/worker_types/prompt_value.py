import json


def clip(text: str, n: int) -> str:
    """Returns `text`, cut after `n` characters and ended with "…" when it runs longer."""
    return text if len(text) <= n else text[: n - 1] + "…"


def quoted(text: str, n: int | None = None) -> str:
    """Returns `text` as one JSON string literal on one line, cut after `n` characters if set.

    Quotes, backslashes, line breaks and the Unicode line and paragraph separators are escaped.
    """
    value = text if n is None else clip(text, n)
    return (
        json.dumps(value, ensure_ascii=False)
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
        .replace("\x85", "\\u0085")
    )
