from pathlib import PurePath

from pydantic import BaseModel


class ClaudeSession(BaseModel):
    """One live Claude Code session of the owner: its identity, folder, status and socket.

    `name` is the session's own name, or its short id when it has none. `socket_path` is the Unix
    socket that accepts peer messages, and None when the session has not opened one.
    `status_updated_at` is the epoch-millisecond time of the session's last status change, when the
    registry records one. `status` is `idle` for a finished session; every other value (`busy`,
    `waiting`, `shell`, any value a newer Claude Code writes) is a working session.
    """

    session_id: str
    name: str
    cwd: str
    status: str
    waiting_for: str | None
    pid: int
    socket_path: str | None
    status_updated_at: int | None = None

    @property
    def short_id(self) -> str:
        """The first 8 characters of the session id."""
        return self.session_id[:8]

    def line(self) -> str:
        """One line naming the session, its status and its folder.

        Returns:
            Text such as `s1-60 (025775a3) idle in jarvis`.
        """
        status = self.status
        if self.status == "waiting" and self.waiting_for:
            status = f"waiting for {self.waiting_for}"
        return f"{self.name} ({self.short_id}) {status} in {PurePath(self.cwd).name}"
