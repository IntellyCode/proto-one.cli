from typing import Literal

from jarvis.contracts.events.event import Event


class SessionFinished(Event):
    """One of the owner's Claude Code sessions replied or finished; `report` holds its text.

    `stage` is `reply` (the turn holding Jarvis's message ended while background work runs),
    `done` (all work ended after an earlier reply; `report` is empty when the final text is
    unchanged) or `both` (the reply arrived with the session idle).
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
            "reply": "replied (background work still running)",
            "done": "finished all its work",
            "both": "replied and finished all its work",
        }[self.stage]
        return f"{lead}: {self.report}" if self.report else lead
