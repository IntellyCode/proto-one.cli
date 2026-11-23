class HelperError(RuntimeError):
    """A helper that reported `failed`, exited before its ready line or missed `READY_S`.

    The message carries the helper's own text or its exit code.
    """
