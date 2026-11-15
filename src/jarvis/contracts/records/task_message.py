from pydantic import BaseModel

from jarvis.contracts.literals import TaskMessageSender


class TaskMessage(BaseModel):
    """One message a background task received after its brief, with its sender.

    `sender` is `owner` for the owner's own typed words and `quick` for System 1's messages,
    answers and relaunch notes.
    """

    sender: TaskMessageSender
    text: str
