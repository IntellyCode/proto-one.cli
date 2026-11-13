class SessionLostError(Exception):
    """A worker session failed to reopen from disk; `session_id` names it."""

    def __init__(self, session_id: str):
        super().__init__(f"Session {session_id} failed to reopen")
        self.session_id = session_id
