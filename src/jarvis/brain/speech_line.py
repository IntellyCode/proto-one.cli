from typing import Literal

from pydantic import BaseModel

SpeechStatus = Literal["queued", "played", "dropped"]


class SpeechLine(BaseModel):
    """One `speak` call of System 1 and where it stands.

    `id` is the speech id `S<n>` the call's result carries and `tool_use_id` the id of the call.
    `text` is the paragraph the call speaks, None until the call's input is complete or when the
    call carries none. `status` is `queued` for a line that waits for or plays its turn, `played`
    for a line that played in full, and `dropped` for a line that left the session.
    """

    id: str
    tool_use_id: str
    text: str | None = None
    status: SpeechStatus

    @property
    def number(self) -> int:
        """Returns the position of the line in its session's numbering, the `n` of `S<n>`."""
        return int(self.id[1:])
