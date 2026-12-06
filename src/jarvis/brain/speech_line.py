from typing import Literal

from pydantic import BaseModel

SpeechStatus = Literal["queued", "held", "played", "cut", "dropped"]


class SpeechLine(BaseModel):
    """One `speak` call of System 1 and where it stands.

    `id` is the speech id `S<n>` the call's result carries and `tool_use_id` the id of the call.
    `text` is the paragraph the call speaks, None until the call's input is complete and for a
    `repeat` of an unknown id; `repeat_of` is the id a repeating call names. `status` is
    `queued` for a line that waits for or plays its turn, `held` for a line System 1 chose not to
    say over the owner, `played` for a line that played in full, `cut` for a line playback
    stopped after `spoken`, and `dropped` for a line that left the session. `reported` marks a
    cut or held line whose notice reached System 1.
    """

    id: str
    tool_use_id: str
    text: str | None = None
    repeat_of: str | None = None
    status: SpeechStatus
    spoken: str = ""
    reported: bool = False

    @property
    def number(self) -> int:
        """Returns the position of the line in its session's numbering, the `n` of `S<n>`."""
        return int(self.id[1:])
