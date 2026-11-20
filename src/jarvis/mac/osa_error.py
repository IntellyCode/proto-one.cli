class OsaError(RuntimeError):
    """An osascript or `open` child that exited with an error; the message is its stderr.

    `returncode` is the child's exit code, None when the error comes from elsewhere.
    """

    def __init__(self, message: str, returncode: int | None = None):
        super().__init__(message)
        self.returncode = returncode
