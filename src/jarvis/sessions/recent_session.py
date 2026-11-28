from datetime import datetime

from pydantic import BaseModel


class RecentSession(BaseModel):
    """One stored Claude Code session: its id, title, folder, last activity and last words."""

    session_id: str
    title: str
    folder: str
    modified: datetime
    last_prompt: str
    last_reply: str
