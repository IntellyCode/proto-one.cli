from pydantic import BaseModel


class AccessConfig(BaseModel):
    """The folders and files on this Mac that stay closed to Jarvis's reads.

    `deny_read` holds path patterns (`~` for the home folder, `**` for any depth) that every
    session's file tools (Claude Code's `Read`, `Glob` and `Grep`) leave closed.
    """

    deny_read: list[str]
