class UsagePausedError(Exception):
    """A session was refused because Claude usage is spent; the message is the refusal line."""
