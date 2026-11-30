from typing import Literal

from jarvis.contracts.events.event import Event


class SessionFinished(Event):
    """One of the owner's Claude Code sessions replied or finished; `report` holds its text.

    `stage` is `reply` (a reply text arrived while the session works on), `done` (the session
    closed) or `both` (the reply arrived with the session idle, or the session finished all its
    work).
    """

    session_id: str
    name: str
    cwd: str
    stage: Literal["reply", "done", "both"]
    report: str

    @property
    def text(self) -> str:
        """The `[Session <name>]` line text that tells a reply from a completion."""
        lead = {
            "reply": "replied",
            "done": "finished all its work",
            "both": "replied and finished all its work",
        }[self.stage]
        return f"{lead}: {self.report}" if self.report else lead
