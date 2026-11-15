class OsaError(RuntimeError):
    """An osascript or `open` child that exited with an error; the message is its stderr."""
