def names(values: list[str]) -> str:
    """Returns the values as one comma-separated list, `none` for no value."""
    return ", ".join(values) if values else "none"
